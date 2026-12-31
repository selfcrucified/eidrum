import argparse
import os
import threading
import webbrowser
from pathlib import Path
from .server import Server
from .lifecycle import LifecycleOwner, start_auto_backup
from .brand import default_bureau_data_path


def main():
    parser = argparse.ArgumentParser(description="EIDRUM local assistant")
    data_base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--port", type=int, default=0, help="Local port (0 selects a free port)")
    parser.add_argument("--desktop", action="store_true", help="Open a native window using pywebview")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if args.data_dir is None:
        args.data_dir = default_bureau_data_path(data_base, migrate=True)
    server = Server(args.data_dir / "chat.sqlite3", port=args.port)
    print(f"EIDRUM: {server.url}\nData: {args.data_dir}", flush=True)

    if args.desktop:
        try:
            import webview
        except ImportError:
            server.server_close()
            parser.error("Install pywebview or launch without --desktop")
        window = webview.create_window(
            "EIDRUM", server.url, width=1100, height=760, min_size=(620, 480)
        )
        owner = LifecycleOwner(server, on_stopped=window.destroy).start()
        try:
            webview.start()
        except KeyboardInterrupt:
            pass
        finally:
            if not owner.stopped.is_set():
                owner.close_normal_blocking()
    else:
        owner = LifecycleOwner(server).start()
        if not args.no_browser:
            threading.Timer(0.25, lambda: webbrowser.open(server.url)).start()
        try:
            owner.stopped.wait()
        except KeyboardInterrupt:
            owner.close_normal_blocking()


if __name__ == "__main__":
    main()