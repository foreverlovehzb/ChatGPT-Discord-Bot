import unittest
from unittest.mock import Mock, patch

from src.repo_clone_skill import RepoCloneError, RepoCloneSkill


class TestRepoCloneSkill(unittest.TestCase):
    def setUp(self):
        self.skill = RepoCloneSkill(default_workspace="./tmp_clone_workspace")
        self.user_id = "u1"

    @patch("src.repo_clone_skill.requests.get")
    def test_login_success_with_token(self, mock_get):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_get.return_value = mock_response

        message = self.skill.login(
            user_id=self.user_id,
            server_url="https://git.example.com/",
            auth_type="token",
            secret="abc123"
        )

        self.assertIn("登录成功", message)
        self.assertEqual(self.skill.sessions[self.user_id].server_url, "https://git.example.com")
        mock_get.assert_called_once()

    def test_login_basic_requires_username(self):
        with self.assertRaises(RepoCloneError):
            self.skill.login(
                user_id=self.user_id,
                server_url="https://git.example.com",
                auth_type="basic",
                secret="password",
                username=""
            )

    def test_clone_repository_requires_login(self):
        with self.assertRaises(RepoCloneError):
            self.skill.clone_repository(
                user_id=self.user_id,
                repo_http_url="https://git.example.com/team/sample.git"
            )

    @patch("src.repo_clone_skill.Path.mkdir")
    @patch("src.repo_clone_skill.Path.exists")
    @patch.object(RepoCloneSkill, "_run_git")
    @patch("src.repo_clone_skill.requests.get")
    def test_clone_repository_success(
        self,
        mock_get,
        mock_run_git,
        mock_exists,
        _mock_mkdir
    ):
        login_response = Mock()
        login_response.status_code = 200
        mock_get.return_value = login_response

        self.skill.login(
            user_id=self.user_id,
            server_url="https://git.example.com",
            auth_type="token",
            secret="abc123"
        )

        mock_exists.return_value = False
        message = self.skill.clone_repository(
            user_id=self.user_id,
            repo_http_url="https://git.example.com/team/sample.git",
            target_dir="./my_repos"
        )

        self.assertIn("已克隆仓库", message)
        self.assertEqual(mock_run_git.call_count, 1)

    @patch.object(RepoCloneSkill, "_fetch_gitlab_projects")
    def test_clone_all_projects_empty(self, mock_fetch):
        mock_fetch.return_value = []
        self.skill.sessions[self.user_id] = self.skill.sessions.get(
            self.user_id,
            type("Session", (), {
                "server_url": "https://git.example.com",
                "auth_type": "token",
                "username": None,
                "secret": "x"
            })()
        )

        message = self.skill.clone_all_projects(user_id=self.user_id)
        self.assertEqual(message, "当前账号下没有可克隆的工程。")

    @patch.object(RepoCloneSkill, "clone_repository")
    @patch.object(RepoCloneSkill, "_fetch_gitlab_projects")
    def test_clone_all_projects_with_partial_failure(self, mock_fetch, mock_clone):
        self.skill.sessions[self.user_id] = type("Session", (), {
            "server_url": "https://git.example.com",
            "auth_type": "token",
            "username": None,
            "secret": "x"
        })()
        mock_fetch.return_value = [
            {"http_url_to_repo": "https://git.example.com/team/a.git"},
            {"http_url_to_repo": "https://git.example.com/team/b.git"}
        ]

        def side_effect(*args, **kwargs):
            if kwargs["repo_http_url"].endswith("/b.git"):
                raise RepoCloneError("failed")
            return "ok"

        mock_clone.side_effect = side_effect
        message = self.skill.clone_all_projects(user_id=self.user_id)

        self.assertIn("成功 1 / 总计 2", message)
        self.assertIn("失败列表", message)


if __name__ == "__main__":
    unittest.main()
