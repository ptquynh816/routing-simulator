"""Trình điều phối mô phỏng đa tiến trình Distance Vector và đối chiếu Dijkstra.

Chức năng chính:
- Đọc file topology và khởi chạy mỗi nút thành 1 tiến trình hệ điều hành độc lập
  (chạy `src/router.py`) qua `subprocess.Popen`.
- Giám sát đồng thời stdout của tất cả tiến trình router bằng `select.select` trên
  pipe không chặn, tự động ghi log tổng hợp cho từng lần chạy vào thư mục `logs/`.
- Khi có tùy chọn `--change-link U V NEW_COST --change-at-round R`, gửi gói tin UDP
  `LINK_UPDATE` trên loopback `127.0.0.1` tới cả 2 đầu mút U và V đúng round R.
- Tự động phát hiện hội tụ toàn mạng (mọi router đạt `Status: STABLE` 3 round liên tiếp)
  hoặc chờ hết số round tối đa, sau đó gửi gói tin UDP `SHUTDOWN` để các router dừng
  gọn gàng và xuất `logs/final_dv_<ID>.json`.
- Tự động đối chiếu chi phí cuối cùng từ `final_dv_<ID>.json` với kết quả tối ưu từ
  `src/dijkstra.py` (`compute_all_shortest_paths`) và in `CROSS-CHECK PASSED` hoặc
  liệt kê chi tiết các cặp nút bị lệch.

Cách chạy từ thư mục gốc dự án (routing-simulator/):
    python3 src/simulator.py --topology topologies/topo_6nodes.json --interval 0.5 --rounds 15
    python3 src/simulator.py --topology topologies/topo_3nodes.json --interval 0.5 --rounds 60 \
        --change-link X Y 60 --change-at-round 5
    python3 src/simulator.py --topology topologies/topo_3nodes.json --poisoned-reverse \
        --interval 0.5 --rounds 15 --change-link X Y 60 --change-at-round 5
"""

from __future__ import annotations

import argparse
import copy
import os
import re
import select
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

# Thêm thư mục gốc dự án vào sys.path (tính động, không dùng đường dẫn tuyệt đối cứng)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.dijkstra import compute_all_shortest_paths
from src.utils import encode_packet, load_final_dv, load_topology

# Khớp với MAX_STARTUP_DELAY trong src/router.py để đồng bộ mốc gửi LINK_UPDATE
MAX_STARTUP_DELAY = 0.2
# Số round liên tiếp Status: STABLE để xác nhận 1 nút đã hội tụ (AGENTS.md mục 3.4)
CONVERGENCE_STABLE_ROUNDS = 3

# Biểu thức chính quy phân tích log từng round do router.py in ra stdout
ROUND_HEADER_RE = re.compile(r"^=== \[Node (?P<node>[^\]]+)\] Round (?P<round>\d+) ===$")
STATUS_LINE_RE = re.compile(r"^Status:\s*(?P<status>UPDATED|STABLE)\s*$")

Number = Union[int, float]


def _parse_cost(raw: str) -> Number:
    """Chuyển chuỗi chi phí từ CLI sang int (ưu tiên) hoặc float không âm."""
    try:
        val = int(raw)
    except ValueError:
        try:
            val = float(raw)
        except ValueError as exc:
            raise ValueError(f"Chi phí mới không hợp lệ: {raw!r}") from exc
    if val < 0:
        raise ValueError(f"Chi phí liên kết phải không âm, nhận được: {val}")
    return val


def build_updated_topology(
    topology: Mapping[str, Any],
    change_link: Optional[Tuple[str, str, Number]],
) -> Dict[str, Any]:
    """Tạo bản sao topology đã áp dụng thay đổi chi phí liên kết (nếu có) để chạy Dijkstra."""
    effective = copy.deepcopy(dict(topology))
    if change_link is None:
        return effective

    u, v, new_cost = change_link
    updated = False
    for link in effective["links"]:
        if {link["u"], link["v"]} == {u, v}:
            link["cost"] = new_cost
            updated = True
            break

    if not updated:
        raise ValueError(f"Không tìm thấy liên kết vô hướng ({u}, {v}) trong topology.")
    return effective


def send_link_update(
    ctrl_sock: socket.socket,
    topology: Mapping[str, Any],
    u: str,
    v: str,
    new_cost: Number,
) -> None:
    """Gửi gói tin UDP LINK_UPDATE trên loopback 127.0.0.1 tới cả 2 đầu mút U và V.

    Vì liên kết là vô hướng nên nút U nhận thông báo chi phí tới hàng xóm V đổi thành
    new_cost, đồng thời nút V cũng nhận thông báo chi phí tới hàng xóm U đổi thành new_cost.
    """
    addr_u = (topology["nodes"][u]["host"], topology["nodes"][u]["port"])
    addr_v = (topology["nodes"][v]["host"], topology["nodes"][v]["port"])

    pkt_for_u = {"type": "LINK_UPDATE", "neighbor": v, "new_cost": new_cost}
    pkt_for_v = {"type": "LINK_UPDATE", "neighbor": u, "new_cost": new_cost}

    ctrl_sock.sendto(encode_packet(pkt_for_u), addr_u)
    ctrl_sock.sendto(encode_packet(pkt_for_v), addr_v)


def send_shutdown_all(
    ctrl_sock: socket.socket,
    topology: Mapping[str, Any],
) -> None:
    """Gửi gói tin UDP SHUTDOWN tới tất cả tiến trình router để dừng gọn gàng."""
    pkt_bytes = encode_packet({"type": "SHUTDOWN"})
    for node_id in sorted(topology["nodes"].keys()):
        info = topology["nodes"][node_id]
        ctrl_sock.sendto(pkt_bytes, (info["host"], info["port"]))


def cross_check_with_dijkstra(
    topology: Mapping[str, Any],
    log_dir: Path,
    change_link: Optional[Tuple[str, str, Number]] = None,
) -> Tuple[bool, List[str]]:
    """Đọc logs/final_dv_<ID>.json của mọi nút và đối chiếu chi phí với Dijkstra.

    Theo mục 3.4 AGENTS.md:
    - Mọi cặp (source, dest) bắt buộc phải có `dv_cost == dijkstra_cost`.
    - Khi có nhiều đường đi hòa chi phí tối ưu, `next_hop` có thể khác nhau.

    Returns:
        Tuple (passed, report_lines).
    """
    effective_topo = build_updated_topology(topology, change_link)
    ls_tables = compute_all_shortest_paths(effective_topo)
    node_ids = sorted(topology["nodes"].keys())

    lines: List[str] = []
    lines.append("=== CROSS-CHECK: DISTANCE VECTOR vs DIJKSTRA (LINK STATE) ===")

    total_pairs = 0
    matched_pairs = 0
    mismatches: List[str] = []
    tie_hop_notes: List[str] = []
    convergence_summary: List[str] = []

    for src in node_ids:
        final_path = log_dir / f"final_dv_{src}.json"
        if not final_path.is_file():
            mismatches.append(f"  - Thiếu file kết quả: {final_path}")
            continue

        dv_data = load_final_dv(log_dir, src)
        dv_table = dv_data.get("table", {})
        conv_round = dv_data.get("converged_round", -1)
        conv_label = str(conv_round) if conv_round != -1 else "NOT_CONVERGED"
        convergence_summary.append(f"{src}:{conv_label}")

        for dest in node_ids:
            total_pairs += 1
            if dest not in dv_table:
                mismatches.append(f"  - ({src} -> {dest}): thiếu mục trong final_dv_{src}.json")
                continue

            dv_cost = dv_table[dest]["cost"]
            dv_hop = dv_table[dest]["next_hop"]
            ls_cost = ls_tables[src][dest]["cost"]
            ls_hop = ls_tables[src][dest]["next_hop"]

            if dv_cost == ls_cost:
                matched_pairs += 1
                if dv_hop != ls_hop:
                    tie_hop_notes.append(
                        f"  - ({src} -> {dest}): cùng chi phí tối ưu {dv_cost} "
                        f"(DV next_hop={dv_hop}, Dijkstra next_hop={ls_hop})"
                    )
            else:
                mismatches.append(
                    f"  - ({src} -> {dest}): LỆCH chi phí! "
                    f"DV={dv_cost} (hop={dv_hop}) != Dijkstra={ls_cost} (hop={ls_hop})"
                )

    lines.append("Converged rounds: " + ", ".join(convergence_summary))
    lines.append(f"Matched cost pairs: {matched_pairs}/{total_pairs}")

    if tie_hop_notes:
        lines.append("Ghi chú hòa chi phí tối ưu (hợp lệ):")
        lines.extend(tie_hop_notes)

    if not mismatches and total_pairs == len(node_ids) * len(node_ids):
        lines.append("CROSS-CHECK PASSED")
        return True, lines

    lines.append("CROSS-CHECK FAILED — Các cặp nút bị lệch:")
    lines.extend(mismatches)
    return False, lines


def _sanitize_run_name(raw: str) -> str:
    """Làm sạch tên lần chạy để tạo tên file log hợp lệ."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw.strip())
    return cleaned or "run"


def run_simulation(args: argparse.Namespace) -> int:
    """Khởi chạy toàn bộ mô phỏng đa tiến trình, điều phối sự kiện và cross-check."""
    topology = load_topology(args.topology)
    node_ids = sorted(topology["nodes"].keys())

    # Kiểm tra hợp lệ tham số --change-link và --change-at-round
    change_link: Optional[Tuple[str, str, Number]] = None
    if (args.change_link is None) != (args.change_at_round is None):
        raise ValueError(
            "Phải truyền đồng thời cả --change-link U V NEW_COST và --change-at-round R."
        )

    if args.change_link is not None:
        u, v, raw_cost = args.change_link
        new_cost = _parse_cost(raw_cost)
        if u not in topology["nodes"] or v not in topology["nodes"]:
            raise ValueError(f"Nút trong --change-link ({u}, {v}) không tồn tại trong topology.")
        if not any({lk["u"], lk["v"]} == {u, v} for lk in topology["links"]):
            raise ValueError(f"Liên kết ({u}, {v}) không tồn tại trong {args.topology}.")
        if args.change_at_round < 1 or args.change_at_round > args.rounds:
            raise ValueError(
                f"--change-at-round ({args.change_at_round}) phải nằm trong [1, {args.rounds}]."
            )
        change_link = (u, v, new_cost)

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    # Xóa các file final_dv_*.json cũ trong log_dir để tránh nhầm kết quả giữa các lần chạy
    for stale_file in log_dir.glob("final_dv_*.json"):
        stale_file.unlink()

    # Đặt tên file log riêng cho từng lần chạy để không ghi đè lịch sử các kịch bản
    if args.run_name:
        run_label = _sanitize_run_name(args.run_name)
    else:
        topo_stem = Path(args.topology).stem
        pr_tag = "pr" if args.poisoned_reverse else "nopr"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_label = f"{topo_stem}_{pr_tag}_{ts}"

    sim_log_path = log_dir / f"sim_{run_label}.log"

    # Tìm đường dẫn tương đối tới src/router.py (không dùng đường dẫn tuyệt đối cứng)
    router_rel = Path("src") / "router.py"
    router_script = router_rel if router_rel.is_file() else Path(__file__).with_name("router.py")

    # Tạo socket UDP điều khiển để simulator gửi LINK_UPDATE và SHUTDOWN qua loopback
    ctrl_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    procs: Dict[str, subprocess.Popen[bytes]] = {}
    fd_to_node: Dict[int, str] = {}
    line_buffers: Dict[str, bytes] = {}

    # Trạng thái theo dõi tiến độ round và chuỗi STABLE của từng tiến trình router
    active_round_header: Dict[str, int] = {n: 0 for n in node_ids}
    completed_round: Dict[str, int] = {n: 0 for n in node_ids}
    stable_streak: Dict[str, int] = {n: 0 for n in node_ids}

    link_update_sent = change_link is None
    link_update_ready_at: Optional[float] = None
    shutdown_sent = False

    startup_delay = min(MAX_STARTUP_DELAY, args.interval * 0.5)
    # Độ trễ nhỏ sau khi kết thúc round R-1 để chắc chắn router đã gửi xong DV đầu round R
    inject_offset = min(0.08, args.interval * 0.2)

    with sim_log_path.open("w", encoding="utf-8") as sim_log:

        def log_line(text: str) -> None:
            """In đồng thời ra màn hình và lưu vào file log của lần chạy."""
            print(text, flush=True)
            sim_log.write(text + "\n")
            sim_log.flush()

        log_line("=== ROUTING SIMULATOR (MULTI-PROCESS DISTANCE VECTOR) ===")
        log_line(
            f"Topology: {args.topology} | Nodes: {', '.join(node_ids)} | "
            f"Poisoned Reverse: {'ON' if args.poisoned_reverse else 'OFF'} | "
            f"Interval: {args.interval}s | Max rounds: {args.rounds}"
        )
        if change_link is not None:
            log_line(
                f"Scheduled LINK_UPDATE: ({change_link[0]} <-> {change_link[1]}) "
                f"-> new_cost={change_link[2]} at Round {args.change_at_round}"
            )
        log_line(f"Log file: {sim_log_path}")

        def process_router_line(node_id: str, line: str) -> None:
            """Phân tích từng dòng stdout từ router để cập nhật round & trạng thái hội tụ."""
            log_line(line)

            m_hdr = ROUND_HEADER_RE.match(line)
            if m_hdr and m_hdr.group("node") == node_id:
                active_round_header[node_id] = int(m_hdr.group("round"))
                return

            m_st = STATUS_LINE_RE.match(line)
            if m_st:
                status = m_st.group("status")
                completed_round[node_id] = active_round_header[node_id]
                if status == "STABLE":
                    stable_streak[node_id] += 1
                else:
                    stable_streak[node_id] = 0

        try:
            # Khởi chạy mỗi nút là 1 tiến trình hệ điều hành độc lập (PID riêng, cổng UDP riêng)
            spawn_time = time.monotonic()
            for node_id in node_ids:
                cmd = [
                    sys.executable,
                    str(router_script),
                    "--id",
                    node_id,
                    "--topology",
                    args.topology,
                    "--interval",
                    str(args.interval),
                    "--rounds",
                    str(args.rounds),
                    "--log-dir",
                    str(log_dir),
                ]
                if args.poisoned_reverse:
                    cmd.append("--poisoned-reverse")

                # Dùng pipe nhị phân kết hợp os.read() + select.select() để đọc đồng thời
                # stdout của nhiều tiến trình mà không gặp lỗi nghẽn bộ đệm văn bản.
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                assert proc.stdout is not None
                procs[node_id] = proc
                fd_to_node[proc.stdout.fileno()] = node_id
                line_buffers[node_id] = b""

            pid_info = ", ".join(f"{n}(PID={procs[n].pid})" for n in node_ids)
            log_line(f"[Simulator] Đã khởi chạy {len(node_ids)} tiến trình router: {pid_info}")

            # Mốc thời gian dự phòng chỉ kích hoạt nếu cả 2 nút không báo hoàn thành Round R-1
            # (neo sau khi thấy Round 1 đầu tiên để không bị lệch bởi thời gian khởi động Python)
            first_round1_time: Optional[float] = None

            # Giới hạn thời gian tổng của mô phỏng để tránh treo nếu xảy ra lỗi bất thường
            hard_deadline = spawn_time + startup_delay + (args.rounds + 5) * args.interval + 10.0

            # Vòng lặp sự kiện chính: gom log từ mọi router, bơm LINK_UPDATE đúng round và gửi SHUTDOWN
            while fd_to_node:
                now = time.monotonic()
                if now > hard_deadline:
                    log_line("[Simulator] CẢNH BÁO: Quá thời gian tối đa, gửi SHUTDOWN khẩn cấp.")
                    send_shutdown_all(ctrl_sock, topology)
                    shutdown_sent = True
                    break

                if first_round1_time is None and any(r >= 1 for r in completed_round.values()):
                    first_round1_time = now

                # Kiểm tra điều kiện gửi LINK_UPDATE đúng round R chỉ định
                if not link_update_sent and change_link is not None:
                    u, v, new_cost = change_link
                    target_r = args.change_at_round
                    if target_r == 1:
                        if link_update_ready_at is None:
                            link_update_ready_at = spawn_time + startup_delay + inject_offset
                    elif (
                        completed_round[u] >= target_r - 1
                        and completed_round[v] >= target_r - 1
                        and link_update_ready_at is None
                    ):
                        # Cả 2 đầu mút vừa hoàn thành Round R-1 và bước vào pha Receive của Round R
                        link_update_ready_at = now + inject_offset

                    fallback_expired = (
                        target_r > 1
                        and first_round1_time is not None
                        and now >= first_round1_time + (target_r - 1) * args.interval + max(1.0, args.interval)
                    )
                    should_send_link = (
                        (link_update_ready_at is not None and now >= link_update_ready_at)
                        or fallback_expired
                    )
                    if should_send_link:
                        send_link_update(ctrl_sock, topology, u, v, new_cost)
                        link_update_sent = True
                        # Đặt lại chuỗi đếm ổn định để yêu cầu hội tụ lại sau khi thay đổi liên kết
                        for n in node_ids:
                            stable_streak[n] = 0
                        log_line(
                            f"[Simulator] Round {target_r}: Đã gửi LINK_UPDATE qua UDP tới "
                            f"{u} và {v} (new_cost={new_cost})."
                        )

                # Kiểm tra điều kiện hội tụ toàn mạng: mọi nút đều STABLE 3 round liên tiếp
                if not shutdown_sent and link_update_sent:
                    min_round_needed = (
                        args.change_at_round + CONVERGENCE_STABLE_ROUNDS
                        if change_link is not None
                        else CONVERGENCE_STABLE_ROUNDS
                    )
                    all_converged = all(
                        stable_streak[n] >= CONVERGENCE_STABLE_ROUNDS
                        and completed_round[n] >= min_round_needed
                        for n in node_ids
                    )
                    if all_converged:
                        log_line(
                            "[Simulator] Toàn bộ router đã hội tụ (3 round STABLE liên tiếp). "
                            "Gửi SHUTDOWN qua UDP..."
                        )
                        send_shutdown_all(ctrl_sock, topology)
                        shutdown_sent = True

                # Chờ dữ liệu mới từ các pipe stdout của tiến trình con (tối đa 0.05s mỗi nhịp)
                readable_fds, _, _ = select.select(list(fd_to_node.keys()), [], [], 0.05)
                for fd in readable_fds:
                    node_id = fd_to_node[fd]
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        # Pipe đóng (EOF): xả nốt dòng cuối còn trong bộ đệm nếu có
                        leftover = line_buffers[node_id].decode("utf-8", errors="replace").strip()
                        if leftover:
                            process_router_line(node_id, leftover)
                        del fd_to_node[fd]
                        continue

                    line_buffers[node_id] += chunk
                    while b"\n" in line_buffers[node_id]:
                        raw_line, line_buffers[node_id] = line_buffers[node_id].split(b"\n", 1)
                        text_line = raw_line.decode("utf-8", errors="replace").rstrip("\r")
                        process_router_line(node_id, text_line)

            # Nếu các router đã chạy hết max_rounds mà chưa gửi SHUTDOWN, gửi nhắc nhẹ cho nút còn chạy
            if not shutdown_sent and any(p.poll() is None for p in procs.values()):
                log_line("[Simulator] Đã đạt giới hạn round, gửi SHUTDOWN tới các router còn chạy.")
                send_shutdown_all(ctrl_sock, topology)
                shutdown_sent = True

            # Chờ toàn bộ tiến trình con kết thúc hoàn toàn để đảm bảo final_dv_<ID>.json đã ghi xong
            bad_exits = []
            for node_id in node_ids:
                proc = procs[node_id]
                try:
                    rc = proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        rc = proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        rc = proc.wait()
                if rc != 0:
                    bad_exits.append(f"{node_id}(rc={rc})")

            if bad_exits:
                log_line(
                    f"[Simulator] CẢNH BÁO: Một số tiến trình router thoát với mã lỗi: "
                    f"{', '.join(bad_exits)}"
                )

        except KeyboardInterrupt:
            log_line("\n[Simulator] Nhận Ctrl+C, gửi SHUTDOWN tới toàn bộ router...")
            send_shutdown_all(ctrl_sock, topology)
            for proc in procs.values():
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=2.0)
            return 130
        finally:
            for proc in procs.values():
                if proc.stdout is not None and not proc.stdout.closed:
                    proc.stdout.close()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            ctrl_sock.close()

        # Đối chiếu tự động bảng định tuyến cuối cùng của DV với Dijkstra
        passed, report_lines = cross_check_with_dijkstra(
            topology=topology,
            log_dir=log_dir,
            change_link=change_link,
        )
        for line in report_lines:
            log_line(line)

        return 0 if passed else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Điều phối mô phỏng đa tiến trình Distance Vector và cross-check với Dijkstra."
    )
    parser.add_argument(
        "--topology",
        required=True,
        help="Đường dẫn tương đối tới file topology JSON (VD: topologies/topo_6nodes.json).",
    )
    parser.add_argument(
        "--poisoned-reverse",
        action="store_true",
        help="Bật cơ chế Poisoned Reverse trên tất cả router.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.5,
        help="Thời gian mỗi round tính bằng giây (mặc định: 0.5; dùng 1.0 khi live demo).",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=60,
        help="Số round tối đa cho mỗi router (mặc định: 60).",
    )
    parser.add_argument(
        "--change-link",
        nargs=3,
        metavar=("U", "V", "NEW_COST"),
        default=None,
        help="Thay đổi chi phí liên kết vô hướng giữa U và V thành NEW_COST.",
    )
    parser.add_argument(
        "--change-at-round",
        type=int,
        default=None,
        help="Số thứ tự round gửi bản tin LINK_UPDATE (dùng kèm --change-link).",
    )
    parser.add_argument(
        "--log-dir",
        default="logs",
        help="Thư mục lưu log từng lần chạy và final_dv_<ID>.json (mặc định: logs).",
    )
    parser.add_argument(
        "--run-name",
        default=None,
        help="Tên định danh cho file log lần chạy logs/sim_<run_name>.log (tùy chọn).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        return run_simulation(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"[Simulator] LỖI: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
