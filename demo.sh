#!/usr/bin/env bash
# ==============================================================================
# Script chạy nhanh các kịch bản Live Demo cho dự án Routing Simulator.
#
# Cơ chế hoạt động:
# - Mỗi kịch bản gọi `src/simulator.py`, trình này dùng `subprocess.Popen` để
#   khởi chạy MỖI router thành 1 tiến trình hệ điều hành độc lập (`src/router.py`).
# - Các tiến trình router chỉ giao tiếp nội bộ qua socket UDP (`SOCK_DGRAM`) trên
#   giao diện loopback `127.0.0.1` (cổng 5001-5010), hoàn toàn an toàn mạng.
# - `simulator.py` mở 1 socket UDP điều khiển để gửi `LINK_UPDATE` đúng round
#   và gửi `SHUTDOWN` khi toàn mạng hội tụ, rồi tự động đối chiếu với Dijkstra.
#
# Cách sử dụng (từ thư mục gốc dự án):
#   ./demo.sh 6nodes           # Kịch bản 1: Hội tụ bình thường 6 nút + cross-check
#   ./demo.sh cti              # Kịch bản 2: Count-to-Infinity (tắt PR, X-Y: 4->60)
#   ./demo.sh pr               # Kịch bản 3: Poisoned Reverse (bật PR, X-Y: 4->60)
#   ./demo.sh plot             # Vẽ biểu đồ d_Y(X) từ log kịch bản 2 & 3
#   ./demo.sh all              # Chạy lần lượt Kịch bản 1 -> 2 -> 3 -> vẽ biểu đồ
#   ./demo.sh pr --live        # Chạy chậm (interval=1.0s) để Live Demo / bắt tcpdump
# ==============================================================================

set -euo pipefail

# Chuyển thư mục làm việc về gốc dự án dựa theo vị trí tương đối của script
cd "$(dirname "${BASH_SOURCE[0]}")"

SCENARIO="${1:-help}"
MODE_FLAG="${2:-}"

# Chu kỳ mặc định 0.5s/round; truyền --live hoặc biến môi trường INTERVAL=1.0 khi demo trực tiếp
if [[ "${MODE_FLAG}" == "--live" ]]; then
    INTERVAL="${INTERVAL:-1.0}"
else
    INTERVAL="${INTERVAL:-0.5}"
fi

print_help() {
    cat <<'EOF'
Cách dùng: ./demo.sh <kịch_bản> [--live]

Danh sách kịch bản:
  test   (0) : Kiểm thử gửi/nhận UDP JSON DV_UPDATE giữa 2 tiến trình (5001 <-> 5002)
  ls         : Chạy thuật toán Link State (Dijkstra) độc lập trên topo 6 nút
  6nodes (1) : Kịch bản 1 — Topo 6 nút chuẩn (Kurose & Ross) + cross-check Dijkstra
  cti    (2) : Kịch bản 2 — Count-to-Infinity (topo 3 nút, tắt PR, X-Y: 4->60 tại Round 5)
  pr     (3) : Kịch bản 3 — Poisoned Reverse (topo 3 nút, bật PR, X-Y: 4->60 tại Round 5)
  plot   (4) : Vẽ biểu đồ biến thiên chi phí d_Y(X) từ log kịch bản 2 & 3 (matplotlib)
  all        : Chạy tuần tự Kịch bản 1 -> 2 -> 3 và vẽ biểu đồ (nếu đã cài matplotlib)

Tùy chọn:
  --live     : Đặt --interval 1.0 giây/round để quan sát chậm khi thuyết trình/bắt tcpdump
EOF
}

run_test_udp() {
    echo ">>> [0] Kiểm thử UDP Echo 2 tiến trình trên loopback 127.0.0.1 (cổng 5001-5002)"
    echo "    Gợi ý bắt gói tin ở terminal khác:"
    echo "    sudo tcpdump -i lo -nn -A udp portrange 5001-5002"
    python3 tests/test_udp_echo.py --rounds 3 --interval "${INTERVAL}"
}

run_dijkstra() {
    echo ">>> [LS] Chạy Link State (Dijkstra) độc lập trên topologies/topo_6nodes.json"
    python3 src/dijkstra.py --topology topologies/topo_6nodes.json
}

run_6nodes() {
    echo ">>> [1] Kịch bản 1: Hội tụ Distance Vector trên topo 6 nút (interval=${INTERVAL}s)"
    echo "    Gợi ý bắt gói tin ở terminal khác:"
    echo "    sudo tcpdump -i lo udp portrange 5001-5006 -w captures/01_dv_6nodes_normal.pcap"
    python3 src/simulator.py \
        --topology topologies/topo_6nodes.json \
        --interval "${INTERVAL}" \
        --rounds 15 \
        --run-name 6nodes_normal
}

run_cti() {
    echo ">>> [2] Kịch bản 2: Count-to-Infinity (TẮT Poisoned Reverse, X-Y: 4->60 tại Round 5)"
    echo "    Gợi ý bắt gói tin ở terminal khác:"
    echo "    sudo tcpdump -i lo udp portrange 5001-5003 -w captures/02_count_to_infinity_no_pr.pcap"
    python3 src/simulator.py \
        --topology topologies/topo_3nodes.json \
        --interval "${INTERVAL}" \
        --rounds 60 \
        --change-link X Y 60 \
        --change-at-round 5 \
        --run-name cti_no_pr
}

run_pr() {
    echo ">>> [3] Kịch bản 3: Khắc phục bằng Poisoned Reverse (BẬT PR, X-Y: 4->60 tại Round 5)"
    echo "    Gợi ý bắt gói tin ở terminal khác:"
    echo "    sudo tcpdump -i lo udp portrange 5001-5003 -w captures/03_poisoned_reverse.pcap"
    python3 src/simulator.py \
        --topology topologies/topo_3nodes.json \
        --poisoned-reverse \
        --interval "${INTERVAL}" \
        --rounds 15 \
        --change-link X Y 60 \
        --change-at-round 5 \
        --run-name cti_with_pr
}

run_plot() {
    echo ">>> [4] Vẽ biểu đồ so sánh biến thiên chi phí d_Y(X) (tắt PR vs bật PR)"
    python3 scripts/plot_convergence.py \
        --no-pr logs/sim_cti_no_pr.log \
        --with-pr logs/sim_cti_with_pr.log \
        --output logs/convergence_dY_X.png \
        --print-data
}

case "${SCENARIO}" in
    0|test)
        run_test_udp
        ;;
    ls|dijkstra)
        run_dijkstra
        ;;
    1|6nodes)
        run_6nodes
        ;;
    2|cti)
        run_cti
        ;;
    3|pr)
        run_pr
        ;;
    4|plot)
        run_plot
        ;;
    all)
        run_6nodes
        echo ""
        run_cti
        echo ""
        run_pr
        echo ""
        if python3 -c "import matplotlib" >/dev/null 2>&1; then
            run_plot
        else
            echo ">>> [4] Bỏ qua bước vẽ ảnh PNG vì chưa cài matplotlib."
            echo "    Cài bằng: sudo apt install -y python3-matplotlib && ./demo.sh plot"
        fi
        ;;
    -h|--help|help)
        print_help
        ;;
    *)
        echo "Kịch bản không hợp lệ: '${SCENARIO}'" >&2
        echo "" >&2
        print_help >&2
        exit 1
        ;;
esac
