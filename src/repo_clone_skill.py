import base64
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from src.logger import logger


class RepoCloneError(Exception):
    pass


@dataclass
class LoginSession:
    server_url: str
    auth_type: str
    username: Optional[str]
    secret: str


class RepoCloneSkill:
    def __init__(self, default_workspace: Optional[str] = None):
        self.default_workspace = default_workspace or os.getenv("REPO_CLONE_DEFAULT_DIR", "./cloned_projects")
        self.sessions: Dict[str, LoginSession] = {}

    def login(
        self,
        user_id: str,
        server_url: str,
        auth_type: str,
        secret: str,
        username: Optional[str] = None
    ) -> str:
        normalized_auth_type = auth_type.strip().lower()
        if normalized_auth_type not in {"token", "basic"}:
            raise RepoCloneError("auth_type 仅支持 token 或 basic。")

        if normalized_auth_type == "basic" and not username:
            raise RepoCloneError("basic 登录必须提供 username。")

        session = LoginSession(
            server_url=self._normalize_server_url(server_url),
            auth_type=normalized_auth_type,
            username=username.strip() if username else None,
            secret=secret.strip()
        )
        self._verify_login(session)
        self.sessions[user_id] = session
        logger.info("Repo clone skill login success for user=%s server=%s", user_id, session.server_url)
        return f"登录成功，已保存会话：{session.server_url}"

    def logout(self, user_id: str) -> str:
        if user_id in self.sessions:
            del self.sessions[user_id]
            return "已退出登录并清除会话。"
        return "当前没有可清除的登录会话。"

    def clone_repository(self, user_id: str, repo_http_url: str, target_dir: Optional[str] = None) -> str:
        session = self._require_login(user_id)
        normalized_repo_url = self._normalize_repo_http_url(repo_http_url)
        target_root = self._resolve_target_root(target_dir)
        repo_name = self._extract_repo_name(normalized_repo_url)
        destination = target_root / repo_name
        header = self._build_auth_header(session)

        if destination.exists():
            if not (destination / ".git").exists():
                raise RepoCloneError(f"目标路径已存在且不是 Git 仓库：{destination}")
            self._run_git(["git", "-C", str(destination), "-c", f"http.extraHeader={header}", "pull", "--ff-only"])
            return f"已更新仓库：{repo_name} -> {destination}"

        self._run_git(["git", "-c", f"http.extraHeader={header}", "clone", normalized_repo_url, str(destination)])
        return f"已克隆仓库：{repo_name} -> {destination}"

    def clone_all_projects(self, user_id: str, target_dir: Optional[str] = None) -> str:
        session = self._require_login(user_id)
        projects = self._fetch_gitlab_projects(session)
        if not projects:
            return "当前账号下没有可克隆的工程。"

        success = 0
        failed: List[Tuple[str, str]] = []

        for project in projects:
            url = project["http_url_to_repo"]
            try:
                self.clone_repository(user_id=user_id, repo_http_url=url, target_dir=target_dir)
                success += 1
            except Exception as exc:
                failed.append((url, str(exc)))

        summary = [f"批量克隆完成：成功 {success} / 总计 {len(projects)}"]
        if failed:
            summary.append("失败列表：")
            for url, message in failed[:20]:
                summary.append(f"- {url} -> {message}")
            if len(failed) > 20:
                summary.append(f"- ... 其余 {len(failed) - 20} 个失败项未展示")
        return "\n".join(summary)

    def _verify_login(self, session: LoginSession) -> None:
        endpoint = f"{session.server_url}/api/v4/user"
        timeout = 20
        try:
            if session.auth_type == "token":
                response = requests.get(
                    endpoint,
                    headers={"PRIVATE-TOKEN": session.secret},
                    timeout=timeout
                )
            else:
                response = requests.get(
                    endpoint,
                    auth=(session.username or "", session.secret),
                    timeout=timeout
                )
        except requests.RequestException as exc:
            raise RepoCloneError(f"登录校验失败：{exc}") from exc

        if response.status_code >= 400:
            raise RepoCloneError(
                f"登录失败，HTTP {response.status_code}：请检查地址、账号或凭据。"
            )

    def _fetch_gitlab_projects(self, session: LoginSession) -> List[Dict]:
        projects: List[Dict] = []
        page = 1
        per_page = 100
        timeout = 30

        while True:
            endpoint = (
                f"{session.server_url}/api/v4/projects"
                f"?membership=true&simple=true&per_page={per_page}&page={page}"
            )
            try:
                if session.auth_type == "token":
                    response = requests.get(
                        endpoint,
                        headers={"PRIVATE-TOKEN": session.secret},
                        timeout=timeout
                    )
                else:
                    response = requests.get(
                        endpoint,
                        auth=(session.username or "", session.secret),
                        timeout=timeout
                    )
            except requests.RequestException as exc:
                raise RepoCloneError(f"获取工程列表失败：{exc}") from exc

            if response.status_code >= 400:
                raise RepoCloneError(
                    f"获取工程列表失败，HTTP {response.status_code}：{response.text[:200]}"
                )

            current_page_items = response.json()
            if not current_page_items:
                break

            for item in current_page_items:
                if item.get("http_url_to_repo"):
                    projects.append(item)

            if len(current_page_items) < per_page:
                break
            page += 1

        return projects

    def _build_auth_header(self, session: LoginSession) -> str:
        if session.auth_type == "token":
            username = session.username or "oauth2"
            raw_value = f"{username}:{session.secret}"
        else:
            raw_value = f"{session.username}:{session.secret}"

        encoded = base64.b64encode(raw_value.encode("utf-8")).decode("utf-8")
        return f"Authorization: Basic {encoded}"

    def _run_git(self, command: List[str]) -> None:
        try:
            result = subprocess.run(
                command,
                check=False,
                text=True,
                capture_output=True,
                timeout=600
            )
        except subprocess.TimeoutExpired as exc:
            raise RepoCloneError("git 命令执行超时。") from exc

        if result.returncode != 0:
            output = (result.stderr or result.stdout or "").strip()
            raise RepoCloneError(output or "git 命令执行失败。")

    @staticmethod
    def _normalize_server_url(server_url: str) -> str:
        normalized = server_url.strip().rstrip("/")
        if not normalized.startswith("http://") and not normalized.startswith("https://"):
            raise RepoCloneError("server_url 必须以 http:// 或 https:// 开头。")
        return normalized

    @staticmethod
    def _normalize_repo_http_url(repo_http_url: str) -> str:
        normalized = repo_http_url.strip()
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"}:
            raise RepoCloneError("repo_url 仅支持 HTTP/HTTPS。")
        return normalized

    def _resolve_target_root(self, target_dir: Optional[str]) -> Path:
        root = Path(target_dir.strip() if target_dir else self.default_workspace).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    @staticmethod
    def _extract_repo_name(repo_http_url: str) -> str:
        repo_name = Path(urlparse(repo_http_url).path).name
        if repo_name.endswith(".git"):
            repo_name = repo_name[:-4]
        if not repo_name:
            raise RepoCloneError("无法从 repo_url 提取仓库名称。")
        return repo_name

    def _require_login(self, user_id: str) -> LoginSession:
        session = self.sessions.get(user_id)
        if not session:
            raise RepoCloneError("尚未登录，请先执行 /repo_login。")
        return session
