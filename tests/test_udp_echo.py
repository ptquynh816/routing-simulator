"""Script kiểm thử trao đổi gói tin JSON DV_UPDATE qua UDP giữa 2 tiến trình.

Mục đích:
1. Xác minh 2 tiến trình Python độc lập (Node X trên 127.0.0.1:5001 và Node Y
   trên 127.0.0.1:5002) có thể gửi/nhận bản tin JSON 'DV_UPDATE' và 'SHUTDOWN'
   đúng chuẩn Interface Contract qua giao diện loopback (lo).
2. Giúp sinh viên chạy thử và tập bắt gói tin thực tế bằng tcpdump ở một terminal khác:
   sudo tcpdump -i lo -nn -A udp portrange 5001-5010

Cách chạy từ thư mục gốc dự án (routing-simulator/):
   python3 tests/test_udp_echo.py
   python3 tests/test_udp_echo.py --rounds 5 --interval 1.0
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict

# Thêm thư mục gốc dự án vào sys.path (tính động theo vị trí file, không hardcode đường dẫn)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.utils import decode_packet, encode_packet, load_topology

# Kích thước buffer nhận UDP (đủ lớn cho bản tin JSON Distance Vector)
BUFFER_SIZE = 4096

# Vector khởi tạo mẫu theo topologies/topo_3nodes.json (X-Y=4, Y-Z=1, X-Z=50)
SAMPLE_VECTOR_X: Dict[str, int] = {"X": 0, "Y": 4, "Z": 50}
SAMPLE_VECTOR_Y: Dict[str, int] = {"X": 4, "Y": 0, "Z": 1}


def run_responder(
    host: str, port: int, expected_rounds: int, timeout: float
) -> int:
    """Chạy tiến trình Node Y: lắng nghe UDP, nhận DV_UPDATE và gửi trả DV_UPDATE.

    Trả về 0 nếu nhận đủ gói tin hợp lệ và nhận lệnh SHUTDOWN; ngược lại trả về 1.
    """
    received_rounds = 0

    # Tạo socket UDP (AF_INET = IPv4, SOCK_DGRAM = UDP không kết nối)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        # Cho phép tái sử dụng ngay cổng UDP nếu tiến trình trước vừa tắt
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Gắn socket vào 127.0.0.1:5002 để chỉ nhận gói tin nội bộ loopback
        sock.bind((host, port))
        # Đặt timeout để recvfrom() không bị treo vô hạn nếu tiến trình gửi gặp lỗi
        sock.settimeout(timeout)

        print(f"[Node Y | {host}:{port}] Đang lắng nghe UDP...", flush=True)

        while True:
            try:
                raw_data, sender_addr = sock.recvfrom(BUFFER_SIZE)
            except socket.timeout:
                print(
                    f"[Node Y] Hết thời gian chờ ({timeout:.1f}s) sau khi nhận "
                    f"{received_rounds}/{expected_rounds} round.",
                    flush=True,
                )
                return 1

            packet = decode_packet(raw_data)
            pkt_type = packet.get("type")

            if pkt_type == "SHUTDOWN":
                print(
                    f"[Node Y] Nhận SHUTDOWN từ {sender_addr[0]}:{sender_addr[1]}. Kết thúc.",
                    flush=True,
                )
                break

            if pkt_type != "DV_UPDATE":
                print(f"[Node Y] Nhận gói tin không mong đợi: {packet}", flush=True)
                return 1

            received_rounds += 1
            round_num = packet["round"]
            print(
                f"[Node Y] Nhận DV_UPDATE round {round_num} từ Node {packet['sender']} "
                f"({sender_addr[0]}:{sender_addr[1]}): {packet['vector']}",
                flush=True,
            )

            # Đóng gói bản tin DV_UPDATE phản hồi đúng Interface Contract mục 3.2
            reply = {
                "type": "DV_UPDATE",
                "sender": "Y",
                "round": round_num,
                "poisoned_reverse": False,
                "vector": SAMPLE_VECTOR_Y,
            }
            sock.sendto(encode_packet(reply), sender_addr)
            print(
                f"[Node Y] Đã gửi phản hồi DV_UPDATE round {round_num} -> "
                f"{sender_addr[0]}:{sender_addr[1]}",
                flush=True,
            )

    if received_rounds != expected_rounds:
        print(
            f"[Node Y] LỖI: Kỳ vọng {expected_rounds} round nhưng nhận {received_rounds}.",
            flush=True,
        )
        return 1
    return 0


def run_sender(
    host: str,
    port: int,
    peer_host: str,
    peer_port: int,
    rounds: int,
    interval: float,
    recv_timeout: float = 2.0,
) -> int:
    """Chạy tiến trình Node X: gửi DV_UPDATE sang Node Y và kiểm tra gói tin phản hồi."""
    # Bind rõ cổng 5001 cho Node X để cả chiều gửi và chiều nhận đều nằm trong 5001-5010
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        # Timeout cho mỗi lần chờ phản hồi từ Node Y để phát hiện mất gói hoặc lỗi cổng
        sock.settimeout(recv_timeout)

        print(
            f"[Node X | {host}:{port}] Bắt đầu gửi {rounds} round tới {peer_host}:{peer_port}",
            flush=True,
        )

        for r in range(1, rounds + 1):
            # Tạo bản tin DV_UPDATE đúng chuẩn JSON mục 3.2
            packet = {
                "type": "DV_UPDATE",
                "sender": "X",
                "round": r,
                "poisoned_reverse": False,
                "vector": SAMPLE_VECTOR_X,
            }
            sock.sendto(encode_packet(packet), (peer_host, peer_port))
            print(
                f"[Node X] Đã gửi DV_UPDATE round {r} -> {peer_host}:{peer_port}: "
                f"{packet['vector']}",
                flush=True,
            )

            try:
                raw_reply, reply_addr = sock.recvfrom(BUFFER_SIZE)
            except socket.timeout:
                print(
                    f"[Node X] LỖI: Quá thời gian chờ ({recv_timeout:.1f}s) phản hồi ở round {r}.",
                    flush=True,
                )
                return 1

            reply = decode_packet(raw_reply)
            # Kiểm tra tính toàn vẹn của bản tin JSON phản hồi
            if (
                reply.get("type") != "DV_UPDATE"
                or reply.get("sender") != "Y"
                or reply.get("round") != r
                or reply.get("vector") != SAMPLE_VECTOR_Y
            ):
                print(f"[Node X] LỖI: Bản tin phản hồi sai định dạng: {reply}", flush=True)
                return 1

            print(
                f"[Node X] Nhận phản hồi hợp lệ round {r} từ Node {reply['sender']} "
                f"({reply_addr[0]}:{reply_addr[1]}): {reply['vector']}",
                flush=True,
            )

            if r < rounds and interval > 0:
                time.sleep(interval)

        # Gửi lệnh SHUTDOWN đúng chuẩn mục 3.2 để tiến trình Node Y dừng gọn gàng
        shutdown_pkt = {"type": "SHUTDOWN"}
        sock.sendto(encode_packet(shutdown_pkt), (peer_host, peer_port))
        print(f"[Node X] Đã gửi SHUTDOWN tới {peer_host}:{peer_port}.", flush=True)

    return 0


def run_two_process_test(topology_path: str, rounds: int, interval: float) -> int:
    """Điều phối chạy 2 tiến trình hệ điều hành độc lập (Node X và Node Y)."""
    topo = load_topology(topology_path)
    node_x = topo["nodes"]["X"]
    node_y = topo["nodes"]["Y"]

    # Timeout tổng cho Node Y phải lớn hơn tổng thời gian chạy của tất cả các round
    responder_timeout = max(5.0, rounds * interval + 3.0)
    script_rel = Path("tests") / "test_udp_echo.py"
    script_path = script_rel if script_rel.is_file() else Path(__file__)

    print("=== BẮT ĐẦU KIỂM THỬ UDP ECHO 2 TIẾN TRÌNH (127.0.0.1) ===", flush=True)
    print(
        f"Topology: {topology_path} | Rounds: {rounds} | Interval: {interval}s\n"
        f"Node X: {node_x['host']}:{node_x['port']} <-> Node Y: {node_y['host']}:{node_y['port']}",
        flush=True,
    )

    # Khởi chạy tiến trình Node Y (nhận & phản hồi) trước bằng subprocess.Popen
    proc_y = subprocess.Popen(
        [
            sys.executable,
            str(script_path),
            "--role",
            "responder",
            "--topology",
            topology_path,
            "--rounds",
            str(rounds),
            "--timeout",
            str(responder_timeout),
        ]
    )

    # Chờ ngắn 0.3s để Node Y kịp gọi bind() cổng UDP 5002, tránh mất gói đầu tiên (race condition)
    time.sleep(0.3)

    # Khởi chạy tiến trình Node X (chủ động gửi) song song
    proc_x = subprocess.Popen(
        [
            sys.executable,
            str(script_path),
            "--role",
            "sender",
            "--topology",
            topology_path,
            "--rounds",
            str(rounds),
            "--interval",
            str(interval),
        ]
    )

    # Chờ cả 2 tiến trình con kết thúc an toàn với giới hạn thời gian
    wait_limit = responder_timeout + 5.0
    try:
        rc_x = proc_x.wait(timeout=wait_limit)
        rc_y = proc_y.wait(timeout=wait_limit)
    except subprocess.TimeoutExpired:
        print("LỖI: Tiến trình con bị treo quá thời gian chờ, đang ép dừng...", flush=True)
        proc_x.kill()
        proc_y.kill()
        proc_x.wait()
        proc_y.wait()
        return 1

    if rc_x == 0 and rc_y == 0:
        print(
            f"=== KẾT QUẢ: PASS (Trao đổi thành công {rounds} round DV_UPDATE + SHUTDOWN) ===",
            flush=True,
        )
        return 0

    print(
        f"=== KẾT QUẢ: FAIL (exit code Node X = {rc_x}, Node Y = {rc_y}) ===",
        flush=True,
    )
    return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Kiểm thử gửi/nhận gói tin JSON DV_UPDATE qua UDP giữa 2 tiến trình."
    )
    parser.add_argument(
        "--topology",
        default="topologies/topo_3nodes.json",
        help="Đường dẫn tương đối tới file topology (mặc định: topologies/topo_3nodes.json).",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=3,
        help="Số round trao đổi DV_UPDATE (mặc định: 3).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.5,
        help="Khoảng nghỉ (giây) giữa các round (mặc định: 0.5).",
    )
    parser.add_argument(
        "--role",
        choices=("orchestrator", "sender", "responder"),
        default="orchestrator",
        help="Vai trò tiến trình (mặc định: orchestrator tự khởi chạy cả 2 tiến trình con).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Timeout (giây) cho tiến trình responder.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    topo = load_topology(args.topology)
    node_x = topo["nodes"]["X"]
    node_y = topo["nodes"]["Y"]

    if args.role == "responder":
        return run_responder(
            host=node_y["host"],
            port=node_y["port"],
            expected_rounds=args.rounds,
            timeout=args.timeout,
        )
    if args.role == "sender":
        return run_sender(
            host=node_x["host"],
            port=node_x["port"],
            peer_host=node_y["host"],
            peer_port=node_y["port"],
            rounds=args.rounds,
            interval=args.interval,
        )
    return run_two_process_test(
        topology_path=args.topology,
        rounds=args.rounds,
        interval=args.interval,
    )


if __name__ == "__main__":
    sys.exit(main())
