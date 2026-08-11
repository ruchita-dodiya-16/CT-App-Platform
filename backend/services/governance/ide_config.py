"""Static IDE hook / MCP snippet generators."""

from __future__ import annotations

from typing import Any, Dict


class IDEConfigService:
    @staticmethod
    def generate_claude_config(hook_path: str, backend_url: str) -> Dict[str, Any]:
        return {
            "hook_script": hook_path,
            "backend_url": backend_url.rstrip("/"),
            "instructions": "Load the hook script in your Claude Code / desktop workflow.",
        }

    @staticmethod
    def generate_cursor_mcp_config(mcp_path: str, backend_url: str, mcp_url: str = "") -> Dict[str, Any]:
        resolved_mcp_url = mcp_url or backend_url.rstrip("/").removesuffix("/api") + "/mcp"
        return {
            "mcpServers": {
                "cognitivtrust": {
                    "url": resolved_mcp_url,
                    "script": mcp_path,
                }
            }
        }

    @staticmethod
    def generate_antigravity_config(mcp_path: str, backend_url: str, mcp_url: str = "") -> Dict[str, Any]:
        resolved_mcp_url = mcp_url or backend_url.rstrip("/").removesuffix("/api") + "/mcp"
        return {
            "mcpServers": {
                "cognitivtrust": {
                    "url": resolved_mcp_url,
                    "script": mcp_path,
                }
            }
        }

    @staticmethod
    def generate_windsurf_config(mcp_path: str, backend_url: str) -> Dict[str, Any]:
        return {"mcp_path": mcp_path, "backend_url": backend_url.rstrip("/")}

    @staticmethod
    def generate_windsurf_rules(backend_url: str) -> str:
        return f"Governance backend: {backend_url.rstrip('/')}"

    @classmethod
    def get_all_configs(
        cls,
        hook_path: str,
        mcp_path: str,
        backend_url: str,
        mcp_url: str = "",
    ) -> Dict[str, Any]:
        return {
            "claude": cls.generate_claude_config(hook_path, backend_url),
            "cursor": cls.generate_cursor_mcp_config(mcp_path, backend_url, mcp_url),
            "antigravity": cls.generate_antigravity_config(mcp_path, backend_url, mcp_url),
            "windsurf": {
                "mcp": cls.generate_windsurf_config(mcp_path, backend_url),
                "rules": cls.generate_windsurf_rules(backend_url),
            },
        }
