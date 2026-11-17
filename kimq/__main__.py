import argparse
import json
import sys

from kimq.config import load_env
from kimq.db import connect


def main(argv=None):
    from kimq.notify import logger

    try:
        _main(argv)
    except SystemExit:
        raise
    except Exception:
        logger().exception("job failed: %s", argv or sys.argv[1:])
        raise


def _main(argv=None):
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    load_env()
    parser = argparse.ArgumentParser(prog="kimq")
    sub = parser.add_subparsers(dest="cmd", required=True)
    daily = sub.add_parser("daily", help="tạo + QC + đăng 1 bài của acc chính")
    daily.add_argument("--live", action="store_true")
    seed = sub.add_parser("seed", help="chạy các lượt seeding đến hạn")
    seed.add_argument("--dry", action="store_true")
    community = sub.add_parser("community", help="đọc và trả lời comment")
    community.add_argument("--dry", action="store_true")
    sub.add_parser("analyst", help="thu số liệu bài tới mốc 24h/48h/7d")
    sub.add_parser("optimize", help="cập nhật bandit, rollback, learnings")
    research = sub.add_parser("research", help="research v2: quet nguon, loc outlier, gan nhan, tong hop tuan")
    research.add_argument("--synth", action="store_true", help="ep tong hop ngay")
    research.add_argument("--discover", type=int, default=0, help="tim N creator ngach AI VN cho watchlist")
    sub.add_parser("sources", help="xem nguon research va diem")
    sub.add_parser("report", help="gửi báo cáo ngày")
    sub.add_parser("sync-templates")
    sub.add_parser("stop")
    sub.add_parser("start")
    sub.add_parser("status")
    sub.add_parser("telegram")
    args = parser.parse_args(argv)
    conn = connect()

    if args.cmd == "daily":
        from kimq.content import run_daily
        result = run_daily(conn, live=args.live)
    elif args.cmd == "seed":
        from kimq.seeder import run_due
        result = run_due(conn, live=not args.dry)
    elif args.cmd == "community":
        from kimq.community import run
        result = run(conn, live=not args.dry)
    elif args.cmd == "analyst":
        from kimq.analyst import run
        result = run(conn)
    elif args.cmd == "optimize":
        from kimq.optimizer import run
        result = run(conn)
    elif args.cmd == "research":
        from kimq.researcher import run
        result = run(conn, force_synth=args.synth, discover_top=args.discover)
    elif args.cmd == "sources":
        from kimq.researcher import sources_table
        result = sources_table(conn)
    elif args.cmd == "report":
        from kimq.notify import notify
        from kimq.report import daily_report
        text = daily_report(conn)
        notify(text)
        result = {"report": text}
    elif args.cmd == "sync-templates":
        from kimq.catalog import sync
        result = {"templates": sync(conn)}
    elif args.cmd in ("stop", "start"):
        from kimq.guards import set_kill_switch
        set_kill_switch(conn, args.cmd == "stop", "cli")
        result = {"kill_switch": args.cmd == "stop"}
    elif args.cmd == "telegram":
        from kimq.notify import poll_commands
        result = {"handled": poll_commands(conn)}
    else:
        from kimq.report import status_text
        print(status_text(conn))
        return
    from kimq.notify import logger
    logger().info("%s -> %s", args.cmd, json.dumps(result, ensure_ascii=False)[:1000])
    if sys.stdout:
        print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()