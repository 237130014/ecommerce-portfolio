import argparse
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

SUPPLIER_URL = "https://vis.vip.com/"
BROWSERS = {
    "chrome": ("Google", "Chrome", "chrome.exe"),
    "edge": ("Microsoft", "Edge", "msedge.exe"),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, newurl):
        return None


LOCAL_HTTP = build_opener(ProxyHandler({}), NoRedirect())


def read_json(port, path):
    with LOCAL_HTTP.open(f"http://127.0.0.1:{port}{path}", timeout=2) as response:
        return json.load(response)


def browser_endpoint(port):
    version = read_json(port, "/json/version")
    if not version["Browser"].startswith(("Chrome/", "Edg/", "Microsoft Edge/")):
        raise ValueError("Expected a Chrome or Edge debugging endpoint")
    address = urlsplit(version["webSocketDebuggerUrl"])
    if (address.scheme != "ws" or address.netloc not in {f"127.0.0.1:{port}", f"localhost:{port}"}
            or not address.path.startswith("/devtools/browser/")):
        raise ValueError("Expected the browser WebSocket on the supplied loopback port")
    return address.path


def active_profile_port(profile):
    path = profile / "DevToolsActivePort"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) < 2 or not re.fullmatch(r"[0-9]{1,5}", lines[0]):
            return None
        port = int(lines[0])
        if not 1 <= port <= 65535:
            return None
        return port if browser_endpoint(port) == lines[1].strip() else None
    except (OSError, ValueError, KeyError):
        return None


def supplier_status(tabs):
    found_login = False
    for tab in tabs:
        if tab.get("type") != "page":
            continue
        address = urlsplit(tab.get("url", ""))
        if address.scheme != "https":
            continue
        if (address.netloc == "vis.vip.com" and address.path == "/"
                and address.fragment.split("?", 1)[0] == "/app-v/vis-vue-new/index"):
            if tab.get("title") and "供应商" in tab["title"]:
                return "SUPPLIER_HOME"
        if (address.netloc == "vis.vip.com" and address.path == "/login.php"
                or address.netloc == "passport.vip.com" and address.path.startswith("/login")):
            found_login = True
    return "SIGN_IN_REQUIRED" if found_login else "LOADING"


def inspect_port(port):
    browser_endpoint(port)
    return {"port": port, "status": supplier_status(read_json(port, "/json/list"))}


def executable_for(browser):
    for folder in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if location := os.environ.get(folder):
            vendor, product, filename = BROWSERS[browser]
            candidate = Path(location) / vendor / product / "Application" / filename
            if candidate.is_file():
                return candidate
    filename = BROWSERS[browser][2]
    if candidate := shutil.which(filename):
        return Path(candidate)
    raise FileNotFoundError(f"Could not find the installed {browser} browser")


def open_session(browser, wait_seconds):
    local = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    profile = local / "VipshopSkills" / browser
    profile.mkdir(parents=True, exist_ok=True)
    port = active_profile_port(profile)
    if port is not None:
        status = inspect_port(port)
        if status["status"] != "LOADING":
            return status
    executable = executable_for(browser)
    process = subprocess.Popen(
        [str(executable), f"--user-data-dir={profile}", "--remote-debugging-port=0",
         "--remote-debugging-address=127.0.0.1", "--no-first-run", SUPPLIER_URL],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + wait_seconds
    state = None
    while time.monotonic() < deadline:
        if port := active_profile_port(profile):
            state = inspect_port(port)
            if state["status"] != "LOADING":
                return state
        time.sleep(0.4)
    if state is not None:
        return state
    code = process.poll()
    raise RuntimeError(f"Dedicated browser debugging endpoint unavailable (startup code: {code})")


def main():
    parser = argparse.ArgumentParser(description="Open or inspect an authorized Vipshop browser session")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--browser", choices=BROWSERS)
    group.add_argument("--inspect-port", type=int)
    parser.add_argument("--wait-seconds", type=int, default=20)
    options = parser.parse_args()
    if options.inspect_port is not None and not 1 <= options.inspect_port <= 65535:
        parser.error("invalid local debugging port")
    if not 1 <= options.wait_seconds <= 120:
        parser.error("--wait-seconds must be between 1 and 120")
    try:
        result = (inspect_port(options.inspect_port) if options.inspect_port is not None
                  else open_session(options.browser, options.wait_seconds))
    except (OSError, URLError, ValueError, KeyError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
