"""Vẽ biểu đồ so sánh hội tụ chi phí d_Y(X) giữa tắt PR (Count-to-Infinity) và bật PR.

Script đọc file log sinh ra bởi `src/simulator.py` (ví dụ `logs/sim_cti_no_pr.log`
và `logs/sim_cti_with_pr.log`) hoặc file log riêng của router (`router_Y.log`), trích xuất
chuỗi chi phí `d_<node>(<dest>)` theo từng round và vẽ biểu đồ bằng `matplotlib`.

Cách chạy từ thư mục gốc dự án (routing-simulator/):
    python3 scripts/plot_convergence.py \
        --no-pr logs/sim_cti_no_pr.log \
        --with-pr logs/sim_cti_with_pr.log \
        --output logs/convergence_dY_X.png
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

Number = Union[int, float]

# Biểu thức chính quy khớp đúng định dạng bảng định tuyến mục 3.4 trong AGENTS.md
HEADER_RE = re.compile(r"^=== \[Node (?P<node>[^\]]+)\] Round (?P<round>\d+) ===$")
ROW_RE = re.compile(
    r"^(?P<dest>\S+)\s*\|\s*(?P<cost>\S+)\s*\|\s*(?P<hop>\S+)\s*$"
)
LINK_CHANGE_SIM_RE = re.compile(
    r"(?:Scheduled LINK_UPDATE:.*at Round|\[Simulator\] Round)\s+(?P<round>\d+)"
)


def resolve_log_file(path_str: str, node: str) -> Path:
    """Chấp nhận đường dẫn tới file log trực tiếp hoặc thư mục chứa log của 1 lần chạy."""
    path = Path(path_str)
    if path.is_file():
        return path
    if path.is_dir():
        router_log = path / f"router_{node}.log"
        if router_log.is_file():
            return router_log
        sim_logs = sorted(path.glob("sim_*.log"))
        if sim_logs:
            return sim_logs[-1]
    raise FileNotFoundError(
        f"Không tìm thấy file log hợp lệ tại '{path_str}' cho nút '{node}'."
    )


def _parse_cost_token(token: str) -> Optional[Number]:
    """Chuyển chuỗi chi phí trong cột Cost sang số nguyên hoặc số thực."""
    if token.upper() == "INF":
        return None
    try:
        return int(token)
    except ValueError:
        try:
            return float(token)
        except ValueError:
            return None


def parse_cost_series(
    log_path: Path,
    source_node: str = "Y",
    dest_node: str = "X",
) -> Tuple[List[int], List[Number], Optional[int]]:
    """Trích xuất chuỗi (rounds, costs) cho d_<source_node>(<dest_node>) từ file log.

    Hàm đọc được cả file log tổng hợp của simulator (`sim_*.log`) lẫn file log riêng
    của một nút (`router_Y.log`).

    Returns:
        Tuple (rounds, costs, detected_change_round).
    """
    round_to_cost: Dict[int, Number] = {}
    detected_change_round: Optional[int] = None

    active_node: Optional[str] = None
    active_round: Optional[int] = None

    with log_path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line:
                continue

            # Tự động nhận diện round xảy ra LINK_UPDATE nếu có ghi trong log simulator
            if detected_change_round is None:
                m_chg = LINK_CHANGE_SIM_RE.search(line)
                if m_chg:
                    detected_change_round = int(m_chg.group("round"))

            m_hdr = HEADER_RE.match(line)
            if m_hdr:
                active_node = m_hdr.group("node")
                active_round = int(m_hdr.group("round"))
                continue

            if line.startswith("Status:"):
                active_node = None
                active_round = None
                continue

            if active_node == source_node and active_round is not None:
                m_row = ROW_RE.match(line)
                if m_row and m_row.group("dest") == dest_node:
                    cost_val = _parse_cost_token(m_row.group("cost"))
                    if cost_val is not None:
                        round_to_cost[active_round] = cost_val

    if not round_to_cost:
        raise ValueError(
            f"Không trích xuất được dữ liệu d_{source_node}({dest_node}) từ '{log_path}'."
        )

    rounds = sorted(round_to_cost.keys())
    costs = [round_to_cost[r] for r in rounds]
    return rounds, costs, detected_change_round


def format_series_summary(
    label: str,
    rounds: List[int],
    costs: List[Number],
    source_node: str,
    dest_node: str,
) -> str:
    """Tạo chuỗi tóm tắt ngắn gọn quá trình biến thiên chi phí để kiểm tra nhanh."""
    pairs = ", ".join(f"R{r}:{c}" for r, c in zip(rounds, costs))
    return (
        f"[{label}] Số round ghi nhận: {len(rounds)} | "
        f"Giá trị cuối d_{source_node}({dest_node}) = {costs[-1]} (tại Round {rounds[-1]})\n"
        f"  Chuỗi biến thiên: {pairs}"
    )


def plot_convergence(
    rounds_no_pr: List[int],
    costs_no_pr: List[Number],
    rounds_with_pr: List[int],
    costs_with_pr: List[Number],
    source_node: str,
    dest_node: str,
    change_round: Optional[int],
    output_path: Path,
) -> None:
    """Vẽ và lưu biểu đồ so sánh biến thiên chi phí d_Y(X) theo round bằng matplotlib."""
    try:
        # Dùng backend Agg để vẽ và lưu file ảnh PNG ổn định trên WSL2/Linux không cần GUI
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Chưa cài thư viện 'matplotlib'. Cài đặt bằng một trong hai lệnh:\n"
            "  sudo apt install -y python3-matplotlib\n"
            "  hoặc: pip install matplotlib"
        ) from exc

    fig, ax = plt.subplots(figsize=(10.5, 5.6), dpi=200)

    # Đường đỏ: Tắt Poisoned Reverse -> hiện tượng Count-to-Infinity leo thang chậm
    ax.plot(
        rounds_no_pr,
        costs_no_pr,
        color="#d62728",
        marker="o",
        markersize=4,
        linewidth=2.0,
        label="Không Poisoned Reverse (Count-to-Infinity)",
    )

    # Đường xanh: Bật Poisoned Reverse -> loại bỏ vòng lặp 2 nút, hội tụ tức thì
    ax.plot(
        rounds_with_pr,
        costs_with_pr,
        color="#1f77b4",
        marker="s",
        markersize=5,
        linewidth=2.2,
        label="Có Poisoned Reverse",
    )

    # Đường tham chiếu dọc đánh dấu thời điểm gửi LINK_UPDATE
    if change_round is not None:
        ax.axvline(
            x=change_round,
            color="#555555",
            linestyle="--",
            linewidth=1.3,
            label=f"LINK_UPDATE tại Round {change_round}",
        )

    # Đường tham chiếu ngang đánh dấu chi phí tối ưu mới sau khi hội tụ
    optimal_cost = costs_with_pr[-1]
    ax.axhline(
        y=optimal_cost,
        color="#2ca02c",
        linestyle=":",
        linewidth=1.4,
        label=f"Chi phí tối ưu mới ({optimal_cost})",
    )

    ax.set_title(
        f"So sánh tốc độ hội tụ chi phí $d_{{{source_node}}}({dest_node})$ theo Round: "
        f"Count-to-Infinity vs Poisoned Reverse",
        fontsize=12.5,
        fontweight="bold",
        pad=12,
    )
    ax.set_xlabel("Round", fontsize=11)
    ax.set_ylabel(f"Chi phí định tuyến $d_{{{source_node}}}({dest_node})$", fontsize=11)

    max_round = max(rounds_no_pr[-1], rounds_with_pr[-1])
    max_cost = max(max(costs_no_pr), max(costs_with_pr))
    ax.set_xlim(1, max_round + 1)
    ax.set_ylim(0, max_cost + 8)
    ax.grid(True, linestyle="--", alpha=0.45)
    ax.legend(loc="lower right", frameon=True, fontsize=9.5)

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Vẽ biểu đồ so sánh biến thiên chi phí d_Y(X) giữa tắt PR và bật PR."
    )
    parser.add_argument(
        "--no-pr",
        default="logs/sim_cti_no_pr.log",
        help="File log (hoặc thư mục log) của lần chạy tắt Poisoned Reverse.",
    )
    parser.add_argument(
        "--with-pr",
        default="logs/sim_cti_with_pr.log",
        help="File log (hoặc thư mục log) của lần chạy bật Poisoned Reverse.",
    )
    parser.add_argument(
        "--node",
        default="Y",
        help="Nút nguồn cần theo dõi chi phí (mặc định: Y).",
    )
    parser.add_argument(
        "--dest",
        default="X",
        help="Nút đích cần theo dõi chi phí (mặc định: X).",
    )
    parser.add_argument(
        "--change-at-round",
        type=int,
        default=None,
        help="Round gửi LINK_UPDATE (nếu bỏ trống sẽ tự động nhận diện từ log).",
    )
    parser.add_argument(
        "--output",
        default="logs/convergence_dY_X.png",
        help="Đường dẫn tương đối lưu ảnh biểu đồ PNG (mặc định: logs/convergence_dY_X.png).",
    )
    parser.add_argument(
        "--print-data",
        action="store_true",
        help="In chuỗi số liệu trích xuất ra màn hình (hữu ích khi kiểm tra dữ liệu log).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        no_pr_file = resolve_log_file(args.no_pr, args.node)
        with_pr_file = resolve_log_file(args.with_pr, args.node)

        rounds_no_pr, costs_no_pr, chg_no_pr = parse_cost_series(
            no_pr_file, source_node=args.node, dest_node=args.dest
        )
        rounds_with_pr, costs_with_pr, chg_with_pr = parse_cost_series(
            with_pr_file, source_node=args.node, dest_node=args.dest
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"[Plot] LỖI: {exc}", file=sys.stderr)
        return 1

    change_round = args.change_at_round
    if change_round is None:
        change_round = chg_no_pr if chg_no_pr is not None else chg_with_pr

    if args.print_data:
        print(format_series_summary("Không PR", rounds_no_pr, costs_no_pr, args.node, args.dest))
        print(format_series_summary("Có PR", rounds_with_pr, costs_with_pr, args.node, args.dest))
        print(f"Round LINK_UPDATE nhận diện được: {change_round}")

    output_path = Path(args.output)
    try:
        plot_convergence(
            rounds_no_pr=rounds_no_pr,
            costs_no_pr=costs_no_pr,
            rounds_with_pr=rounds_with_pr,
            costs_with_pr=costs_with_pr,
            source_node=args.node,
            dest_node=args.dest,
            change_round=change_round,
            output_path=output_path,
        )
    except RuntimeError as exc:
        print(f"[Plot] {exc}", file=sys.stderr)
        return 1

    print(f"[Plot] Đã lưu biểu đồ hội tụ tại: {output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
