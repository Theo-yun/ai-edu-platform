"""Gitea 初始化：创建教学组织、模板仓库（Python/C++）并上传模板文件，可选批量创建实名账号。

用法：
  python scripts/bootstrap_gitea.py \
      --base-url https://git.class2301.edu.cn --token <admin-token> \
      --org class-2301 --users scripts/users.example.json
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class GiteaAdmin:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"token {self.token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, raw

    def ensure_org(self, org: str) -> None:
        code, _ = self.call("POST", "/api/v1/orgs", {"username": org})
        print(f"[org] {org}: {'created' if code == 201 else f'already exists/ignored ({code})'}")

    def ensure_repo(self, owner: str, repo: str, template: bool = True) -> None:
        code, _ = self.call(
            "POST",
            f"/api/v1/orgs/{owner}/repos",
            {"name": repo, "private": False, "auto_init": True, "template": template, "default_branch": "main"},
        )
        print(f"[repo] {owner}/{repo}: {'created' if code == 201 else f'already exists/ignored ({code})'}")

    def upload_tree(self, owner: str, repo: str, directory: Path, branch: str = "main") -> int:
        uploaded = 0
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(directory).as_posix()
            encoded = urllib.parse.quote(rel)
            content = base64.b64encode(path.read_bytes()).decode("ascii")
            endpoint = f"/api/v1/repos/{owner}/{repo}/contents/{encoded}"
            code, body = self.call(
                "POST",
                endpoint,
                {"content": content, "message": f"chore: bootstrap {rel}", "branch": branch},
            )
            if code in (201, 200):
                uploaded += 1
            elif code in (409, 422):
                existing = self.get_file(owner, repo, rel, branch)
                if not existing or "sha" not in existing:
                    print(f"[warn] update {rel} -> 无法读取现有文件 sha (HTTP {code})")
                    continue
                current = base64.b64decode(existing.get("content") or "")
                if current == path.read_bytes():
                    continue
                new_code, new_body = self.call(
                    "PUT",
                    endpoint,
                    {
                        "content": content,
                        "message": f"chore: update {rel}",
                        "branch": branch,
                        "sha": existing["sha"],
                    },
                )
                if new_code in (200, 201):
                    uploaded += 1
                else:
                    print(f"[warn] update {rel} -> HTTP {new_code}: {new_body}")
            else:
                print(f"[warn] upload {rel} -> HTTP {code}: {body}")
        return uploaded

    def get_file(self, owner: str, repo: str, rel: str, branch: str = "main") -> dict | None:
        encoded = urllib.parse.quote(rel)
        code, body = self.call(
            "GET",
            f"/api/v1/repos/{owner}/{repo}/contents/{encoded}?ref={urllib.parse.quote(branch)}",
        )
        if code == 200 and isinstance(body, dict):
            return body
        return None

    def ensure_user(self, user: dict) -> None:
        code, body = self.call(
            "POST",
            "/api/v1/admin/users",
            {
                "username": user["username"],
                "email": user["email"],
                "password": user["password"],
                "must_change_password": True,
                "send_notify": False,
            },
        )
        status = "created" if code == 201 else f"exists/ignored ({code})"
        print(f"[user] {user['username']} <{user['email']}>: {status}")
        if code == 201:
            user_id = body.get("id") if isinstance(body, dict) else None
            if user_id:
                # 补充绑定学号邮箱（如与登录邮箱不同）
                for extra in user.get("extra_emails", []):
                    self.call("POST", f"/api/v1/admin/users/{user_id}/emails", {"emails": [extra]})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gitea 组织/模板/账号初始化")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--org", default="class-2301")
    parser.add_argument("--users", default=None, help="JSON 文件：账号列表")
    parser.add_argument("--templates", default=str(ROOT / "ci_templates"))
    args = parser.parse_args(argv)

    admin = GiteaAdmin(args.base_url, args.token)
    code, me = admin.call("GET", "/api/v1/user")
    if code != 200:
        print(f"token 校验失败 HTTP {code}: {me}", file=sys.stderr)
        return 1
    print(f"[auth] logged in as {me.get('login') if isinstance(me, dict) else me}")

    admin.ensure_org(args.org)
    templates_root = Path(args.templates)
    for lang, repo_name in (("python", "template-python"), ("cpp", "template-cpp")):
        src = templates_root / lang
        if not src.exists():
            print(f"[warn] 模板目录不存在: {src}")
            continue
        admin.ensure_repo(args.org, repo_name, template=True)
        count = admin.upload_tree(args.org, repo_name, src)
        print(f"[template] {repo_name}: uploaded {count} files")

    if args.users:
        users = json.loads(Path(args.users).read_text(encoding="utf-8"))
        for user in users:
            admin.ensure_user(user)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
