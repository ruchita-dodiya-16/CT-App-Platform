"""Pydantic models for plugin manifest validation.

Validates manifest.json files at plugin load time, ensuring correct format,
required values, and no corrupted or missing data.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from plugins.categories import CredentialType, PluginCapability, PluginCategory

logger = logging.getLogger(__name__)

_VALID_CATEGORIES = {e.value for e in PluginCategory}
_VALID_CAPABILITIES = {e.value for e in PluginCapability}
_VALID_CREDENTIAL_TYPES = {e.value for e in CredentialType}


class FormFieldOption(BaseModel):
    value: str
    label: str


class ConnectFormField(BaseModel):
    key: str
    label: str
    type: Literal["url", "password", "text", "email", "select", "toggle", "textarea"]
    required: bool = False
    secret: bool = False
    placeholder: Optional[str] = None
    help: Optional[str] = None
    options: Optional[List[FormFieldOption]] = None


class AdminWarning(BaseModel):
    title: str
    message: str


class OAuthConnectFlow(BaseModel):
    type: Literal["oauth"]
    button_label: str = "Connect"
    button_icon: str = "external_link"
    admin_warning: Optional[AdminWarning] = None


class AppInstallConnectFlow(BaseModel):
    type: Literal["app_install"]
    button_label: str = "Install"
    button_icon: str = "external_link"
    admin_warning: Optional[AdminWarning] = None


class FormConnectFlow(BaseModel):
    type: Literal["form"]
    fields: List[ConnectFormField] = Field(min_length=1)
    submit_label: str = "Connect"
    test_connection: bool = False
    links: Optional[List[Dict[str, Any]]] = None
    post_submit: Optional[Dict[str, Any]] = None


class DeploymentOption(BaseModel):
    key: str
    label: str
    description: Optional[str] = None
    icon: Optional[str] = None
    badge: Optional[str] = None
    flow: Dict[str, Any]


class DeploymentPickerConnectFlow(BaseModel):
    type: Literal["deployment_picker"]
    options: List[DeploymentOption] = Field(min_length=1)


class WizardStep(BaseModel):
    """A single step inside a wizard connect flow."""

    id: str
    title: str
    fields: Optional[List[ConnectFormField]] = None
    action: Optional[str] = None
    asset_key: Optional[str] = None
    test_connection: bool = False


class WizardConnectFlow(BaseModel):
    """Multi-step wizard flow, e.g. the Slack on-prem manifest wizard."""

    type: Literal["wizard"]
    wizard_id: str
    steps: List[WizardStep] = Field(min_length=1)


class NoneConnectFlow(BaseModel):
    type: Literal["none"]


ConnectFlow = Union[
    OAuthConnectFlow,
    AppInstallConnectFlow,
    FormConnectFlow,
    WizardConnectFlow,
    DeploymentPickerConnectFlow,
    NoneConnectFlow,
]


class ScopeDisplay(BaseModel):
    scope: str
    description: str


class SetupSection(BaseModel):
    type: Literal[
        "scopes",
        "app_installations",
        "repositories",
        "chat_config",
        "checklist",
        "setup_guide",
        "custom_panel",
        "byo_setup_guide",
    ]
    steps: Optional[List[str]] = None
    command: Optional[str] = None
    title: Optional[str] = None
    fields: Optional[List[Dict[str, Any]]] = None


class PluginManifest(BaseModel):
    """Validated plugin manifest schema."""

    plugin_id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,49}$")
    display_name: str = Field(min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    category: str
    icon_url: Optional[str] = None
    color: Optional[str] = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    icon_needs_light_bg: bool = False
    order: int = Field(default=100, ge=0, le=999)
    status: Literal["available", "coming_soon", "beta", "internal"] = "available"
    status_label: Optional[str] = Field(default=None, max_length=50)
    admin_required: bool = False
    admin_note: Optional[str] = Field(default=None, max_length=300)
    capabilities: List[str]
    credential_type: str
    supports_refresh: bool = False
    # Legacy single connect_flow — kept for backward-compat with plugins not
    # in the mode-driven roll-out. When connect_flows is present this field
    # defaults to {} and is ignored by BasePlugin.meta.
    connect_flow: Dict[str, Any] = {}
    # Mode-driven flows: {"cloud": {...}, "on_prem": {...}}
    connect_flows: Optional[Dict[str, Dict[str, Any]]] = None
    scopes_display: List[ScopeDisplay] = []
    setup_sections: List[SetupSection] = []
    # Mode-driven setup sections: {"cloud": [...], "on_prem": [...]}
    setup_sections_by_mode: Optional[Dict[str, List[Dict[str, Any]]]] = None

    @field_validator("category")
    @classmethod
    def _valid_category(cls, v: str) -> str:
        if v not in _VALID_CATEGORIES:
            raise ValueError(f"Invalid category '{v}'. Must be one of: {sorted(_VALID_CATEGORIES)}")
        return v

    @field_validator("capabilities")
    @classmethod
    def _valid_capabilities(cls, v: List[str]) -> List[str]:
        invalid = [c for c in v if c not in _VALID_CAPABILITIES]
        if invalid:
            raise ValueError(f"Invalid capabilities: {invalid}. Must be from: {sorted(_VALID_CAPABILITIES)}")
        return v

    @field_validator("credential_type")
    @classmethod
    def _valid_credential_type(cls, v: str) -> str:
        if v not in _VALID_CREDENTIAL_TYPES:
            raise ValueError(f"Invalid credential_type '{v}'. Must be one of: {sorted(_VALID_CREDENTIAL_TYPES)}")
        return v

    @field_validator("icon_url")
    @classmethod
    def _valid_icon_url(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not (v.startswith("/static/") or v.startswith("http://") or v.startswith("https://")):
            raise ValueError("icon_url must start with /static/ or http(s)://")
        return v

    @model_validator(mode="after")
    def _validate_connect_flow(self) -> "PluginManifest":
        # When connect_flows is provided, connect_flow is optional/empty.
        if self.connect_flows:
            for mode_key, flow in self.connect_flows.items():
                if not isinstance(flow, dict) or not flow.get("type"):
                    raise ValueError(f"connect_flows.{mode_key} must be an object with a 'type' field")
                self._check_flow(flow, context=f"connect_flows.{mode_key}")
            return self

        # Legacy single connect_flow validation.
        flow = self.connect_flow
        flow_type = flow.get("type")
        valid_types = {
            "oauth",
            "app_install",
            "form",
            "deployment_picker",
            "wizard",
            "none",
        }
        if not flow_type and not self.connect_flows:
            raise ValueError("Either 'connect_flow' or 'connect_flows' is required")
        if flow_type and flow_type not in valid_types:
            raise ValueError(f"connect_flow.type '{flow_type}' is invalid. Must be one of: {sorted(valid_types)}")
        if flow_type:
            self._check_flow(flow, context="connect_flow")
        return self

    def _check_flow(self, flow: dict, context: str) -> None:
        """Validate a single flow object (shared between connect_flow and connect_flows)."""
        flow_type = flow.get("type")
        if flow_type == "form":
            fields = flow.get("fields")
            if not fields or not isinstance(fields, list) or len(fields) == 0:
                raise ValueError(f"{context}: type 'form' requires at least one field")
            for f in fields:
                if not isinstance(f, dict) or not f.get("key") or not f.get("label") or not f.get("type"):
                    raise ValueError(f"{context}: each form field requires 'key', 'label', 'type': {f}")
        elif flow_type == "deployment_picker":
            options = flow.get("options")
            if not options or not isinstance(options, list) or len(options) == 0:
                raise ValueError(f"{context}: type 'deployment_picker' requires at least one option")
            for o in options:
                if not isinstance(o, dict) or not o.get("key") or not o.get("label") or not o.get("flow"):
                    raise ValueError(f"{context}: each deployment option requires 'key', 'label', 'flow': {o}")
        elif flow_type == "wizard":
            steps = flow.get("steps")
            if not steps or not isinstance(steps, list) or len(steps) == 0:
                raise ValueError(f"{context}: type 'wizard' requires at least one step")
            for s in steps:
                if not isinstance(s, dict) or not s.get("id") or not s.get("title"):
                    raise ValueError(f"{context}: each wizard step requires 'id' and 'title': {s}")


def load_and_validate(
    manifest_path: Path,
) -> PluginManifest:
    """Load and validate a manifest.json.

    Raises ``ManifestValidationError`` on any failure.
    """
    if not manifest_path.is_file():
        raise ManifestValidationError(f"Manifest file not found: {manifest_path}")

    try:
        raw = manifest_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestValidationError(f"Cannot read manifest {manifest_path}: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ManifestValidationError(f"Invalid JSON in {manifest_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ManifestValidationError(f"Manifest must be a JSON object, got {type(data).__name__}")

    data.pop("$schema", None)

    try:
        return PluginManifest.model_validate(data)
    except Exception as exc:
        raise ManifestValidationError(f"Manifest validation failed for {manifest_path}: {exc}") from exc


class ManifestValidationError(Exception):
    """Raised when a plugin manifest fails validation."""
