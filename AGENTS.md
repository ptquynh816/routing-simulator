# Project Specification & Team Rules: Routing Simulator

## Environment & Constraints
- Môn học: Computer Network (Network Layer — Kurose & Ross Ed. 8, Section 5.2).
- Môi trường: Ubuntu Linux (WSL2), Python 3.8+.
- Chỉ dùng Python Standard Library (`socket`, `json`, `subprocess`, `heapq`, `argparse`, `time`, `pathlib`) trong `src/`. Chỉ dùng `matplotlib` cho script vẽ biểu đồ.
- Mọi gói tin mạng chỉ chạy nội bộ trên loopback `127.0.0.1` (cổng `5001-5010`).
- Không dùng đường dẫn tuyệt đối (hardcoded paths); luôn dùng đường dẫn tương đối.

## Interface Contract (Cả nhóm tuân thủ cố định)
- Mỗi router là 1 process độc lập (`python3 src/router.py`), trao đổi bản tin qua UDP (`SOCK_DGRAM`).
- Tham số CLI chuẩn của `src/router.py`:
  `python3 src/router.py --id <NODE_ID> --topology <PATH> [--poisoned-reverse] [--interval <SEC>] [--rounds <N>]`
- 3 loại bản tin UDP (JSON UTF-8):
  1. `DV_UPDATE`: `{"type": "DV_UPDATE", "sender": "Y", "round": 1, "poisoned_reverse": false, "vector": {"X": 4, "Y": 0, "Z": 1}}`
  2. `LINK_UPDATE`: `{"type": "LINK_UPDATE", "neighbor": "X", "new_cost": 60}`
  3. `SHUTDOWN`: `{"type": "SHUTDOWN"}`
- Khi kết thúc, mỗi router ghi bảng định tuyến cuối cùng ra `logs/final_dv_<NODE_ID>.json` theo dạng:
  `{"node": "Y", "table": {"X": {"cost": 4, "next_hop": "X"}}}`

## Ownership
- Sinh viên A: `src/dijkstra.py`, `src/router.py`.
- Sinh viên B: `topologies/*.json`, `src/utils.py`, `src/simulator.py`, `tests/`, script bắt `.pcap`, biểu đồ.
- Ghi chú cho Agent: Chỉ chỉnh sửa file thuộc phạm vi người dùng yêu cầu; luôn viết comment ngắn gọn bằng tiếng Việt giải thích logic mạng/socket.