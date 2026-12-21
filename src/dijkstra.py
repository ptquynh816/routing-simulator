"""Triển khai thuật toán Link State (Dijkstra) cho dự án Routing Simulator.

Chức năng chính:
- Chạy thuật toán Dijkstra bằng hàng đợi ưu tiên (Min-Heap / heapq) với độ phức tạp O(|E| log |N|).
- Truy vết nút bước nhảy kế tiếp (next_hop) từ cây đường đi ngắn nhất.
- Cung cấp hàm compute_all_shortest_paths(topology) để simulator.py import và cross-check.
- Hỗ trợ chạy độc lập từ CLI:
    python3 src/dijkstra.py --topology topologies/topo_6nodes.json
    python3 src/dijkstra.py --topology topologies/topo_6nodes.json --source U
"""

from __future__ import annotations

import argparse
import heapq
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple, Union

# Thêm thư mục gốc dự án vào sys.path (tính động theo vị trí file, không dùng đường dẫn cứng)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.utils import build_adjacency, format_routing_table, load_topology

Number = Union[int, float]


def get_next_hop(
    source: str,
    dest: str,
    prev: Mapping[str, Optional[str]],
) -> Optional[str]:
    """Truy vết bước nhảy kế tiếp (next_hop) từ nút nguồn source tới đích dest.

    Từ điển prev lưu nút đi trước trực tiếp trên đường đi ngắn nhất:
        source -> ... -> prev[curr] -> curr -> ... -> dest
    Hàm lần ngược từ dest về đến khi gặp nút có prev[curr] == source.
    """
    if dest == source:
        return source
    if prev.get(dest) is None:
        return None

    # Lần ngược chuỗi nút tiền nhiệm cho tới hàng xóm đầu tiên kề với source
    curr = dest
    while prev.get(curr) is not None and prev[curr] != source:
        curr = prev[curr]  # type: ignore[assignment]

    return curr if prev.get(curr) == source else None


def _run_dijkstra_from_adj(
    adj: Mapping[str, Mapping[str, Number]],
    source: str,
    infinity: Number = float("inf"),
) -> Tuple[Dict[str, Number], Dict[str, Optional[str]]]:
    """Lõi thuật toán Dijkstra chạy trên danh sách kề đã xây dựng sẵn (dùng chung nội bộ)."""
    if source not in adj:
        raise KeyError(f"Không tìm thấy nút nguồn '{source}' trong topology.")

    # Khởi tạo: khoảng cách tới mọi nút là vô cùng, riêng nút nguồn bằng 0
    dist: Dict[str, Number] = {node: float("inf") for node in adj}
    prev: Dict[str, Optional[str]] = {node: None for node in adj}
    dist[source] = 0

    # Min-Heap lưu các cặp (chi_phí_tạm_thời, tên_nút) để luôn lấy nút có D(w) nhỏ nhất
    heap: list[Tuple[Number, str]] = [(0, source)]

    while heap:
        cur_dist, u = heapq.heappop(heap)

        # Bỏ qua bản ghi cũ (stale entry) nếu đã tìm được đường ngắn hơn tới u trước đó
        if cur_dist > dist[u]:
            continue

        # Duyệt các hàng xóm theo thứ tự tên nút để kết quả ổn định khi hòa chi phí
        for v, weight in sorted(adj[u].items()):
            # Cạnh có chi phí >= infinity được coi là đứt / không khả dụng
            if weight >= infinity:
                continue

            # Bước làm mịn (relaxation): D(v) = min(D(v), D(u) + c(u, v))
            candidate = cur_dist + weight
            if candidate < dist[v] and candidate < infinity:
                dist[v] = candidate
                prev[v] = u
                heapq.heappush(heap, (candidate, v))

    # Chuẩn hóa các nút không tới được về đúng ngưỡng infinity của topology
    for node in adj:
        if dist[node] >= infinity:
            dist[node] = infinity
            prev[node] = None

    return dist, prev


def run_dijkstra(
    nodes: Union[Mapping[str, Any], Iterable[str]],
    links: Iterable[Mapping[str, Any]],
    source: str,
    infinity: Number = float("inf"),
) -> Tuple[Dict[str, Number], Dict[str, Optional[str]]]:
    """Chạy thuật toán Dijkstra từ một nút nguồn source trên đồ thị vô hướng.

    Args:
        nodes: Dict cấu hình nút (topology['nodes']) hoặc iterable chứa tên các nút.
        links: Danh sách cạnh vô hướng gồm 'u', 'v', 'cost'.
        source: Tên nút nguồn cần tính bảng định tuyến.
        infinity: Ngưỡng vô cùng; cạnh hoặc đường đi có chi phí >= infinity xem như không tới được.

    Returns:
        Tuple (dist, prev):
            - dist: {node_id: chi_phí_ngắn_nhất}
            - prev: {node_id: nút_tiền_nhiệm_trên_đường_đi_ngắn_nhất}
    """
    # Tái sử dụng build_adjacency từ src/utils.py để tạo danh sách kề 2 chiều
    nodes_map = nodes if isinstance(nodes, Mapping) else {n: {} for n in nodes}
    adj = build_adjacency({"nodes": nodes_map, "links": list(links)})
    return _run_dijkstra_from_adj(adj, source, infinity=infinity)


def compute_all_shortest_paths(
    topology: Mapping[str, Any],
) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Tính bảng định tuyến tối ưu cho mọi nút trong topology (giao tiếp với simulator.py).

    Xây dựng danh sách kề 1 lần rồi tái sử dụng cho toàn bộ |N| nút nguồn để giảm
    chi phí dựng đồ thị từ O(|N|*(|N|+|E|)) xuống O(|N|+|E|).

    Returns:
        Dict lồng dạng:
        {
            "U": {
                "U": {"cost": 0, "next_hop": "U"},
                "V": {"cost": 2, "next_hop": "V"},
                ...
            },
            ...
        }
    """
    nodes = topology["nodes"]
    infinity: Number = topology.get("infinity", float("inf"))
    adj = build_adjacency(topology)
    sorted_nodes = sorted(nodes.keys())

    all_tables: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for source in sorted_nodes:
        dist, prev = _run_dijkstra_from_adj(adj, source, infinity=infinity)
        all_tables[source] = {
            dest: {
                "cost": dist[dest],
                "next_hop": get_next_hop(source, dest, prev),
            }
            for dest in sorted_nodes
        }

    return all_tables


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tính bảng định tuyến ngắn nhất bằng thuật toán Link State (Dijkstra)."
    )
    parser.add_argument(
        "--topology",
        required=True,
        help="Đường dẫn tương đối tới file topology JSON (VD: topologies/topo_6nodes.json).",
    )
    parser.add_argument(
        "--source",
        default=None,
        help="Chỉ in bảng định tuyến của một nút nguồn cụ thể (tùy chọn).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    topology = load_topology(args.topology)
    all_tables = compute_all_shortest_paths(topology)

    if args.source is not None:
        if args.source not in all_tables:
            print(
                f"Lỗi: Không tìm thấy nút '{args.source}' trong {args.topology}.",
                file=sys.stderr,
            )
            return 1
        node_ids = [args.source]
    else:
        node_ids = sorted(all_tables.keys())

    # In từng bảng định tuyến theo định dạng chuẩn trong src/utils.py
    blocks = [
        format_routing_table(node_id, None, all_tables[node_id])
        for node_id in node_ids
    ]
    print("\n\n".join(blocks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
