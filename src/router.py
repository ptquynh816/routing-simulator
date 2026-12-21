"""Tiến trình Router độc lập chạy thuật toán Distance Vector (Bellman-Ford) qua UDP.

Mỗi nút trong mạng chạy thành một tiến trình hệ điều hành riêng biệt trên loopback
127.0.0.1, trao đổi bản tin JSON qua giao thức UDP (SOCK_DGRAM) theo chuẩn mục 3
của AGENTS.md.

Cách chạy từ thư mục gốc dự án (routing-simulator/):
    python3 src/router.py --id Y --topology topologies/topo_3nodes.json
    python3 src/router.py --id Y --topology topologies/topo_3nodes.json --poisoned-reverse --interval 0.5 --rounds 60 --log-dir logs
"""

from __future__ import annotations

import argparse
import json
import select
import signal
import socket
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Union

# Thêm thư mục gốc dự án vào sys.path (tính động theo vị trí file, không dùng đường dẫn cứng)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.utils import (
    decode_packet,
    encode_packet,
    format_routing_table,
    get_neighbors,
    load_topology,
    save_final_dv,
)

# Kích thước bộ đệm nhận UDP (đủ lớn cho bản tin JSON Distance Vector)
BUFFER_SIZE = 4096
# Số round liên tiếp bảng định tuyến không đổi để coi là đã hội tụ (theo AGENTS.md mục 3.4)
CONVERGENCE_STABLE_ROUNDS = 3
# Cửa sổ chờ khởi động tối đa giúp mọi tiến trình anh em kịp bind() cổng UDP trước Round 1
MAX_STARTUP_DELAY = 0.2
# Giới hạn số gói rút cạn non-blocking khi hết deadline để tránh giữ gói cũ sang round sau
MAX_DRAIN_PACKETS = 128

Number = Union[int, float]


class _GracefulStop(Exception):
    """Ngoại lệ nội bộ dùng khi nhận tín hiệu SIGTERM để lưu log cuối trước khi thoát."""


class Router:
    """Mô phỏng một router Distance Vector hoạt động theo chu kỳ round."""

    def __init__(
        self,
        node_id: str,
        topology: Mapping[str, Any],
        poisoned_reverse: bool = False,
        interval: float = 0.5,
        max_rounds: int = 60,
        log_dir: Union[str, Path] = "logs",
    ) -> None:
        if node_id not in topology["nodes"]:
            raise KeyError(f"Không tìm thấy nút '{node_id}' trong topology.")
        if interval <= 0:
            raise ValueError(f"Tham số interval phải > 0, nhận được: {interval}")
        if max_rounds < 1:
            raise ValueError(f"Tham số rounds phải >= 1, nhận được: {max_rounds}")

        self.node_id = node_id
        self.infinity: Number = topology["infinity"]
        self.all_nodes = sorted(topology["nodes"].keys())
        self.poisoned_reverse = poisoned_reverse
        self.interval = interval
        self.max_rounds = max_rounds
        self.log_dir = Path(log_dir)

        # Địa chỉ loopback và cổng UDP riêng của router này (chỉ dùng 127.0.0.1)
        node_info = topology["nodes"][node_id]
        self.host: str = node_info["host"]
        self.port: int = node_info["port"]

        # Chi phí liên kết trực tiếp c(self, v) — có thể thay đổi khi nhận LINK_UPDATE
        self.neighbors: Dict[str, Number] = dict(get_neighbors(topology, node_id))
        self.neighbor_addrs: Dict[str, tuple[str, int]] = {
            v: (topology["nodes"][v]["host"], topology["nodes"][v]["port"])
            for v in self.neighbors
        }

        # Bảng lưu Distance Vector mới nhất nhận từ từng hàng xóm v.
        # Đặt d_v(v) = 0 để không làm mất liên kết trực tiếp c(self, v) trước khi gói đầu tiên tới.
        self.neighbor_dvs: Dict[str, Dict[str, Number]] = {
            v: {dest: (0 if dest == v else self.infinity) for dest in self.all_nodes}
            for v in self.neighbors
        }

        # Khởi tạo bảng định tuyến cục bộ: tới chính mình = 0, tới hàng xóm = chi phí trực tiếp
        self.dist: Dict[str, Number] = {}
        self.next_hop: Dict[str, Optional[str]] = {}
        for dest in self.all_nodes:
            if dest == self.node_id:
                self.dist[dest] = 0
                self.next_hop[dest] = self.node_id
            elif dest in self.neighbors and self.neighbors[dest] < self.infinity:
                self.dist[dest] = self.neighbors[dest]
                self.next_hop[dest] = dest
            else:
                self.dist[dest] = self.infinity
                self.next_hop[dest] = None

        # Theo dõi hội tụ: prev_table=None để Round 1 luôn in Status: UPDATED (chuẩn AGENTS.md)
        self.prev_table: Optional[Dict[str, Dict[str, Any]]] = None
        self.stable_streak = 0
        self.converged_round: Optional[int] = None
        self.shutdown_requested = False

        # Bộ đệm đồng bộ theo round: tránh tiến trình nhanh gửi round r+1 làm lệch nhịp
        # tiến trình chậm đang ở round r, đồng thời bỏ qua gói UDP đến trễ/ngược thứ tự.
        self.current_round = 0
        self.last_dv_round: Dict[str, int] = {v: 0 for v in self.neighbors}
        self.future_dvs: list[tuple[int, str, Dict[str, Number]]] = []

    def get_routing_table(self) -> Dict[str, Dict[str, Any]]:
        """Trả về bản sao bảng định tuyến hiện tại theo định dạng chuẩn."""
        return {
            dest: {"cost": self.dist[dest], "next_hop": self.next_hop[dest]}
            for dest in self.all_nodes
        }

    def build_dv_vector_for_neighbor(self, neighbor_id: str) -> Dict[str, Number]:
        """Xây dựng vector khoảng cách gửi riêng cho hàng xóm neighbor_id.

        Quy tắc Poisoned Reverse:
            Nếu bật --poisoned-reverse VÀ next_hop[dest] == neighbor_id
            (với dest != neighbor_id và dest != self.node_id), router gán
            vector[dest] = infinity để tránh vòng lặp 2 nút (2-node loop).
        """
        vector: Dict[str, Number] = {}
        for dest in self.all_nodes:
            if (
                self.poisoned_reverse
                and self.next_hop[dest] == neighbor_id
                and dest != neighbor_id
                and dest != self.node_id
            ):
                vector[dest] = self.infinity
            else:
                vector[dest] = self.dist[dest]
        return vector

    def send_dv_to_neighbors(self, sock: socket.socket, round_num: int) -> None:
        """Pha Send: gửi bản tin JSON DV_UPDATE tới toàn bộ hàng xóm trực tiếp."""
        for neighbor_id in sorted(self.neighbors.keys()):
            packet = {
                "type": "DV_UPDATE",
                "sender": self.node_id,
                "round": round_num,
                "poisoned_reverse": self.poisoned_reverse,
                "vector": self.build_dv_vector_for_neighbor(neighbor_id),
            }
            sock.sendto(encode_packet(packet), self.neighbor_addrs[neighbor_id])

    def _sanitize_vector(self, vector: Mapping[str, Any]) -> Dict[str, Number]:
        """Kiểm tra hợp lệ từng chi phí trong vector nhận được và kẹp trần về self.infinity."""
        sanitized_vector: Dict[str, Number] = {}
        for dest in self.all_nodes:
            val = vector.get(dest, self.infinity)
            if (
                isinstance(val, (int, float))
                and not isinstance(val, bool)
                and val >= 0
            ):
                sanitized_vector[dest] = min(val, self.infinity)
            else:
                sanitized_vector[dest] = self.infinity
        return sanitized_vector

    def _apply_dv_update(
        self, sender: str, pkt_round: int, sanitized_vector: Dict[str, Number]
    ) -> None:
        """Áp dụng DV_UPDATE nếu bản tin không cũ hơn round mới nhất đã nhận từ sender."""
        if pkt_round >= self.last_dv_round[sender]:
            self.neighbor_dvs[sender] = sanitized_vector
            self.last_dv_round[sender] = pkt_round

    def _flush_pending_dvs(self) -> None:
        """Áp dụng các gói DV_UPDATE tương lai đã đến sớm khi router bước tới đúng round."""
        if not self.future_dvs:
            return
        ready: list[tuple[int, str, Dict[str, Number]]] = []
        still_future: list[tuple[int, str, Dict[str, Number]]] = []
        for entry in self.future_dvs:
            if entry[0] <= self.current_round:
                ready.append(entry)
            else:
                still_future.append(entry)
        self.future_dvs = still_future
        for pkt_round, sender, sanitized_vector in sorted(ready, key=lambda x: x[0]):
            self._apply_dv_update(sender, pkt_round, sanitized_vector)

    def handle_packet(self, packet: Mapping[str, Any]) -> Optional[str]:
        """Xử lý 1 bản tin JSON nhận được (DV_UPDATE, LINK_UPDATE hoặc SHUTDOWN)."""
        pkt_type = packet.get("type")

        if pkt_type == "DV_UPDATE":
            sender = packet.get("sender")
            vector = packet.get("vector")
            if sender in self.neighbors and isinstance(vector, dict):
                raw_round = packet.get("round")
                pkt_round = (
                    raw_round
                    if isinstance(raw_round, int) and not isinstance(raw_round, bool)
                    else self.current_round
                )
                sanitized_vector = self._sanitize_vector(vector)
                if pkt_round > self.current_round:
                    # Tạm giữ gói thuộc round lớn hơn để tránh làm lệch nhịp 1-hop/round
                    self.future_dvs.append((pkt_round, sender, sanitized_vector))
                else:
                    self._apply_dv_update(sender, pkt_round, sanitized_vector)
            return None

        if pkt_type == "LINK_UPDATE":
            neighbor = packet.get("neighbor")
            new_cost = packet.get("new_cost")
            # Cập nhật chi phí cạnh trực tiếp ngay khi nhận lệnh điều khiển từ simulator.py
            if (
                neighbor in self.neighbors
                and isinstance(new_cost, (int, float))
                and not isinstance(new_cost, bool)
                and new_cost >= 0
            ):
                self.neighbors[neighbor] = new_cost
                return (
                    f"[Node {self.node_id}] LINK_UPDATE: neighbor {neighbor} "
                    f"-> new_cost={new_cost}"
                )
            return None

        if pkt_type == "SHUTDOWN":
            self.shutdown_requested = True
            return f"[Node {self.node_id}] Received SHUTDOWN. Stopping..."

        return None

    def _receive_one_packet(
        self,
        sock: socket.socket,
        log_callback: Callable[[str], None],
    ) -> bool:
        """Nhận, giải mã và xử lý một gói tin UDP duy nhất; trả về False nếu gặp lỗi socket."""
        try:
            raw_data, _ = sock.recvfrom(BUFFER_SIZE)
        except OSError:
            return False

        try:
            packet = decode_packet(raw_data)
        except (UnicodeDecodeError, json.JSONDecodeError):
            # Bỏ qua gói tin lỗi định dạng để tiến trình router không bị dừng đột ngột
            return True

        msg = self.handle_packet(packet)
        if msg:
            log_callback(msg)
        return True

    def receive_packets_until(
        self,
        sock: socket.socket,
        deadline: float,
        log_callback: Callable[[str], None],
    ) -> None:
        """Pha Receive: chờ gói tin UDP tới mốc thời gian cố định (anchored deadline).

        Neo theo deadline tuyệt đối (time.monotonic()) giúp tránh trôi nhịp cộng dồn
        giữa các round. Sau khi hết giờ, hàm rút cạn các gói còn sẵn trong bộ đệm kernel
        (non-blocking) để chúng không bị trễ sang round kế tiếp.
        """
        while not self.shutdown_requested:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break

            readable, _, _ = select.select([sock], [], [], remaining)
            if not readable:
                # Hết thời gian của round hiện tại
                break

            if not self._receive_one_packet(sock, log_callback):
                return

        # Rút cạn có giới hạn các gói tin đã đến sát mốc hết round trong bộ đệm UDP
        for _ in range(MAX_DRAIN_PACKETS):
            if self.shutdown_requested:
                break
            readable, _, _ = select.select([sock], [], [], 0)
            if not readable:
                break
            if not self._receive_one_packet(sock, log_callback):
                break

    def receive_packets(
        self,
        sock: socket.socket,
        duration: float,
        log_callback: Callable[[str], None],
    ) -> None:
        """Hàm bọc tương thích ngược: nhận gói tin trong khoảng thời gian duration giây."""
        self.receive_packets_until(sock, time.monotonic() + duration, log_callback)

    def recompute_routing_table(self, round_num: int) -> bool:
        """Pha Recompute: áp dụng phương trình Bellman-Ford phân tán.

            d_x(y) = min_v { c(x, v) + d_v(y) }

        Returns:
            True nếu bảng định tuyến thay đổi so với round trước (UPDATED), ngược lại False (STABLE).
        """
        new_dist: Dict[str, Number] = {}
        new_next_hop: Dict[str, Optional[str]] = {}

        for dest in self.all_nodes:
            if dest == self.node_id:
                new_dist[dest] = 0
                new_next_hop[dest] = self.node_id
                continue

            best_cost: Number = self.infinity
            best_hop: Optional[str] = None

            # Duyệt hàng xóm theo thứ tự tên nút để đảm bảo chọn next_hop nhất quán khi hòa chi phí
            for v in sorted(self.neighbors.keys()):
                link_cost = self.neighbors[v]
                if link_cost >= self.infinity:
                    continue
                nbr_cost = self.neighbor_dvs[v].get(dest, self.infinity)
                if nbr_cost >= self.infinity:
                    continue

                candidate = link_cost + nbr_cost
                if candidate < best_cost:
                    best_cost = candidate
                    best_hop = v

            new_dist[dest] = best_cost
            new_next_hop[dest] = best_hop

        self.dist = new_dist
        self.next_hop = new_next_hop

        new_table = self.get_routing_table()
        changed = (self.prev_table is None) or (new_table != self.prev_table)
        self.prev_table = new_table

        # Cập nhật trạng thái hội tụ: bảng giữ nguyên 3 round liên tiếp thì ghi nhận converged_round
        if changed:
            self.stable_streak = 0
            self.converged_round = None
        else:
            self.stable_streak += 1
            if (
                self.stable_streak == CONVERGENCE_STABLE_ROUNDS
                and self.converged_round is None
            ):
                self.converged_round = round_num

        return changed

    def run(self) -> int:
        """Khởi tạo UDP socket, chạy vòng lặp định tuyến theo round và lưu kết quả cuối."""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.log_dir / f"router_{self.node_id}.log"

        # Đăng ký xử lý SIGTERM để lưu file final_dv_<ID>.json nếu simulator.py buộc dừng tiến trình
        def _handle_sigterm(signum: int, frame: Any) -> None:
            raise _GracefulStop()

        prev_handler = signal.signal(signal.SIGTERM, _handle_sigterm)

        # Tạo socket UDP (AF_INET = IPv4, SOCK_DGRAM = không kết nối giống RIP)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        log_file = None
        bound = False

        try:
            # UDP không có trạng thái TIME_WAIT nên có thể bind lại ngay sau khi đóng socket;
            # không bật SO_REUSEADDR để hệ điều hành báo lỗi Errno 98 khi bị trùng cổng router.
            sock.bind((self.host, self.port))
            bound = True
        except OSError as exc:
            # Không ghi đè logs/final_dv_<ID>.json nếu bind thất bại (VD: trùng cổng UDP)
            print(
                f"[Node {self.node_id}] Lỗi bind UDP socket tại {self.host}:{self.port}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            sock.close()
            signal.signal(signal.SIGTERM, prev_handler)
            return 1

        log_file = log_path.open("w", encoding="utf-8")

        def emit(text: str) -> None:
            """In ra stdout và ghi đồng thời vào file log của router."""
            print(text, flush=True)
            log_file.write(text + "\n")
            log_file.flush()

        try:
            # Cửa sổ đồng bộ khởi động: chờ ngắn để các tiến trình router khác kịp bind() cổng
            # trước khi gửi DV_UPDATE Round 1, tránh mất gói đầu tiên (race condition).
            startup_delay = min(MAX_STARTUP_DELAY, self.interval * 0.5)
            self.receive_packets_until(sock, time.monotonic() + startup_delay, emit)

            # Neo mốc bắt đầu vòng lặp để deadline từng round không bị trôi cộng dồn
            loop_start = time.monotonic()

            for round_num in range(1, self.max_rounds + 1):
                if self.shutdown_requested:
                    break

                self.current_round = round_num

                # Pha 1: Phát Distance Vector hiện hành trước khi áp dụng gói mới của round này
                self.send_dv_to_neighbors(sock, round_num)

                # Pha 2: Áp dụng gói round_num đã tới sớm, rồi nhận tiếp tới deadline của round
                self._flush_pending_dvs()
                round_deadline = loop_start + round_num * self.interval
                self.receive_packets_until(sock, round_deadline, emit)

                if self.shutdown_requested:
                    break

                # Pha 3: Tính lại Bellman-Ford và in bảng định tuyến sau mỗi round
                changed = self.recompute_routing_table(round_num)
                status = "UPDATED" if changed else "STABLE"
                table_text = format_routing_table(
                    self.node_id, round_num, self.get_routing_table(), status=status
                )
                emit(table_text + "\n")

        except (KeyboardInterrupt, _GracefulStop):
            emit(f"[Node {self.node_id}] Stopping gracefully...")
        finally:
            # Chỉ xuất file logs/final_dv_<NODE_ID>.json khi tiến trình đã bind() thành công
            if bound:
                converged = self.converged_round if self.converged_round is not None else -1
                save_final_dv(self.log_dir, self.node_id, converged, self.get_routing_table())
            if log_file is not None:
                log_file.close()
            sock.close()
            signal.signal(signal.SIGTERM, prev_handler)

        return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Chạy một tiến trình router Distance Vector (Bellman-Ford + UDP)."
    )
    parser.add_argument(
        "--id",
        required=True,
        dest="node_id",
        help="Tên định danh nút router trong topology (VD: X, Y, Z).",
    )
    parser.add_argument(
        "--topology",
        required=True,
        help="Đường dẫn tương đối tới file topology JSON.",
    )
    parser.add_argument(
        "--poisoned-reverse",
        action="store_true",
        help="Bật cơ chế Poisoned Reverse để chống vòng lặp 2 nút.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.5,
        help="Thời gian mỗi round tính bằng giây (mặc định: 0.5).",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=60,
        help="Số round tối đa trước khi router tự kết thúc (mặc định: 60).",
    )
    parser.add_argument(
        "--log-dir",
        default="logs",
        help="Thư mục lưu file log và final_dv_<ID>.json (mặc định: logs).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    topology = load_topology(args.topology)
    router = Router(
        node_id=args.node_id,
        topology=topology,
        poisoned_reverse=args.poisoned_reverse,
        interval=args.interval,
        max_rounds=args.rounds,
        log_dir=args.log_dir,
    )
    return router.run()


if __name__ == "__main__":
    sys.exit(main())
