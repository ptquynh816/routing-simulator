"""Các hàm tiện ích dùng chung cho dự án Routing Simulator.

Bao gồm:
- Đọc và kiểm tra tính hợp lệ của file topology JSON.
- Xây dựng danh sách kề (đồ thị vô hướng) từ topology.
- Định dạng bảng định tuyến theo đúng chuẩn Interface Contract (AGENTS.md).
- Mã hóa/giải mã gói tin JSON gửi qua UDP (UTF-8) và lưu/đọc kết quả cuối.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple, Union

# Giới hạn an toàn mạng theo AGENTS.md: chỉ dùng loopback 127.0.0.1 và cổng 5001-5010
ALLOWED_HOST = "127.0.0.1"
MIN_PORT = 5001
MAX_PORT = 5010


def load_topology(path: Union[str, Path]) -> Dict[str, Any]:
    """Đọc file topology JSON và kiểm tra cấu trúc cơ bản.

    Args:
        path: Đường dẫn tương đối tới file topology (VD: 'topologies/topo_3nodes.json').

    Returns:
        Dictionary chứa 'infinity', 'nodes' và 'links'.

    Raises:
        FileNotFoundError: Nếu không tìm thấy file topology.
        ValueError: Nếu định dạng JSON hoặc dữ liệu nút/liên kết không hợp lệ.
    """
    topo_path = Path(path)
    if not topo_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file topology: {topo_path}")

    with topo_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    # Kiểm tra các khóa bắt buộc theo Interface Contract mục 3.1
    for required_key in ("infinity", "nodes", "links"):
        if required_key not in data:
            raise ValueError(f"File topology thiếu trường bắt buộc '{required_key}'.")

    infinity = data["infinity"]
    if not isinstance(infinity, (int, float)) or isinstance(infinity, bool) or infinity <= 0:
        raise ValueError(f"Giá trị 'infinity' phải là số dương, nhận được: {infinity!r}")

    nodes = data["nodes"]
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError("Trường 'nodes' phải là dictionary khác rỗng.")

    # Kiểm tra thông tin từng nút và đảm bảo an toàn mạng loopback (127.0.0.1, cổng 5001-5010)
    used_ports = set()
    for node_id, info in nodes.items():
        if not isinstance(info, dict) or "host" not in info or "port" not in info:
            raise ValueError(f"Nút '{node_id}' phải có đủ 'host' và 'port'.")

        host = info["host"]
        port = info["port"]
        if host != ALLOWED_HOST:
            raise ValueError(
                f"Nút '{node_id}' dùng host '{host}' không hợp lệ; chỉ cho phép '{ALLOWED_HOST}'."
            )
        if not isinstance(port, int) or isinstance(port, bool) or not (MIN_PORT <= port <= MAX_PORT):
            raise ValueError(
                f"Cổng của nút '{node_id}' phải là số nguyên trong [{MIN_PORT}, {MAX_PORT}], nhận: {port!r}"
            )
        if port in used_ports:
            raise ValueError(f"Cổng UDP {port} bị trùng lặp giữa các nút.")
        used_ports.add(port)

    links = data["links"]
    if not isinstance(links, list):
        raise ValueError("Trường 'links' phải là danh sách (list).")

    # Kiểm tra từng liên kết vô hướng: 2 đầu mút phải tồn tại, khác nhau và không trùng lặp
    seen_edges = set()
    for link in links:
        if not isinstance(link, dict) or not all(k in link for k in ("u", "v", "cost")):
            raise ValueError(f"Mỗi liên kết phải có đủ 'u', 'v', 'cost': {link!r}")

        u, v, cost = link["u"], link["v"], link["cost"]
        if u not in nodes or v not in nodes:
            raise ValueError(f"Liên kết ({u}, {v}) chứa nút không có trong 'nodes'.")
        if u == v:
            raise ValueError(f"Không cho phép khuyên tự nối (self-loop) tại nút '{u}'.")
        if not isinstance(cost, (int, float)) or isinstance(cost, bool) or cost < 0:
            raise ValueError(f"Chi phí liên kết ({u}, {v}) phải là số không âm, nhận: {cost!r}")

        edge_key = tuple(sorted((u, v)))
        if edge_key in seen_edges:
            raise ValueError(f"Liên kết vô hướng ({u}, {v}) bị khai báo trùng lặp.")
        seen_edges.add(edge_key)

    return data


def build_adjacency(topology: Mapping[str, Any]) -> Dict[str, Dict[str, Union[int, float]]]:
    """Xây dựng danh sách kề cho đồ thị vô hướng từ dữ liệu topology.

    Vì mọi liên kết đều là hai chiều với cùng trọng số 'cost', hàm sẽ thêm
    cả cạnh u -> v và v -> u vào kết quả.

    Returns:
        Dict dạng {node_id: {neighbor_id: cost}}.
    """
    adj: Dict[str, Dict[str, Union[int, float]]] = {
        node_id: {} for node_id in topology["nodes"]
    }
    for link in topology["links"]:
        u, v, cost = link["u"], link["v"], link["cost"]
        adj[u][v] = cost
        adj[v][u] = cost
    return adj


def get_neighbors(
    topology: Mapping[str, Any], node_id: str
) -> Dict[str, Union[int, float]]:
    """Lấy từ điển hàng xóm trực tiếp và chi phí liên kết của một nút."""
    adj = build_adjacency(topology)
    if node_id not in adj:
        raise KeyError(f"Không tìm thấy nút '{node_id}' trong topology.")
    return adj[node_id]


def _extract_cost_and_hop(
    entry: Union[Mapping[str, Any], Tuple[Any, Any]]
) -> Tuple[Any, Optional[str]]:
    """Chuẩn hóa một dòng trong bảng định tuyến (hỗ trợ cả dict và tuple)."""
    if isinstance(entry, Mapping):
        return entry["cost"], entry.get("next_hop")
    if isinstance(entry, tuple) and len(entry) == 2:
        return entry[0], entry[1]
    raise TypeError(
        f"Mục bảng định tuyến phải là dict {{'cost', 'next_hop'}} hoặc tuple (cost, next_hop), nhận: {entry!r}"
    )


def format_routing_table(
    node_id: str,
    round_num: Optional[int],
    table: Mapping[str, Union[Mapping[str, Any], Tuple[Any, Any]]],
    status: Optional[str] = None,
) -> str:
    """Định dạng bảng định tuyến dạng văn bản theo chuẩn mục 3.4 của AGENTS.md.

    Ví dụ đầu ra:
        === [Node Y] Round 1 ===
        Dest | Cost | Next Hop
        -----+------+---------
        X    | 4    | X
        Y    | 0    | Y
        Z    | 1    | Z
        Status: UPDATED

    Args:
        node_id: Tên nút (VD: 'Y').
        round_num: Số thứ tự round hiện tại; truyền None nếu in bảng tĩnh (VD: Dijkstra).
        table: Bảng định tuyến dạng {dest: {'cost': c, 'next_hop': nh}} hoặc {dest: (c, nh)}.
        status: Trạng thái bảng ('UPDATED' hoặc 'STABLE'); bỏ qua nếu là None.

    Returns:
        Chuỗi bảng định tuyến đã căn cột hoàn chỉnh.
    """
    rows = []
    for dest in sorted(table.keys()):
        cost, next_hop = _extract_cost_and_hop(table[dest])
        cost_str = "INF" if cost == float("inf") else str(cost)
        nh_str = "-" if next_hop is None else str(next_hop)
        rows.append((str(dest), cost_str, nh_str))

    # Tính độ rộng tối thiểu của từng cột để khớp đúng định dạng chuẩn "-----+------+---------"
    dest_w = max([4] + [len(r[0]) for r in rows])
    cost_w = max([4] + [len(r[1]) for r in rows])
    nh_w = max([8] + [len(r[2]) for r in rows])

    header = (
        f"=== [Node {node_id}] Round {round_num} ==="
        if round_num is not None
        else f"=== [Node {node_id}] ==="
    )
    col_header = f"{'Dest':<{dest_w}} | {'Cost':<{cost_w}} | Next Hop"
    separator = f"{'-' * (dest_w + 1)}+{'-' * (cost_w + 2)}+{'-' * (nh_w + 1)}"

    lines = [header, col_header, separator]
    for dest_str, cost_str, nh_str in rows:
        lines.append(f"{dest_str:<{dest_w}} | {cost_str:<{cost_w}} | {nh_str}")

    if status is not None:
        lines.append(f"Status: {status}")

    return "\n".join(lines)


def encode_packet(packet: Mapping[str, Any]) -> bytes:
    """Chuyển dictionary bản tin sang chuỗi bytes JSON (UTF-8) để gửi qua UDP."""
    return json.dumps(packet).encode("utf-8")


def decode_packet(data: bytes) -> Dict[str, Any]:
    """Giải mã dữ liệu bytes UDP (UTF-8) thành dictionary bản tin JSON."""
    return json.loads(data.decode("utf-8"))


def save_final_dv(
    log_dir: Union[str, Path],
    node_id: str,
    converged_round: int,
    table: Mapping[str, Union[Mapping[str, Any], Tuple[Any, Any]]],
) -> Path:
    """Lưu bảng định tuyến hội tụ vào file logs/final_dv_<NODE_ID>.json."""
    out_dir = Path(log_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"final_dv_{node_id}.json"

    normalized_table = {}
    for dest in sorted(table.keys()):
        cost, next_hop = _extract_cost_and_hop(table[dest])
        normalized_table[dest] = {"cost": cost, "next_hop": next_hop}

    payload = {
        "node": node_id,
        "converged_round": converged_round,
        "table": normalized_table,
    }
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return out_path


def load_final_dv(log_dir: Union[str, Path], node_id: str) -> Dict[str, Any]:
    """Đọc file kết quả cuối logs/final_dv_<NODE_ID>.json để cross-check."""
    in_path = Path(log_dir) / f"final_dv_{node_id}.json"
    with in_path.open("r", encoding="utf-8") as f:
        return json.load(f)
