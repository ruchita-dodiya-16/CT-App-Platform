"""Map exploit context to a fix plan (strategy and targets)."""

from __future__ import annotations

from project_analysis.Auto.v2_models import ControlPoint, ExploitContext, ExploitType, FixPlan, FixStrategy


class FixPlanner:
    """
    Choose strategy that breaks the exploit path with minimal intervention,
    preferring upstream (source-proximal) control points.
    """

    def plan(self, ctx: ExploitContext) -> FixPlan:
        targets = list(self._fix_targets(ctx))
        strategy = self._pick_strategy(ctx)
        reasoning = self._explain(strategy, ctx, targets)
        return FixPlan(
            strategy=strategy,
            control_point=ctx.control_point,
            fix_targets=tuple(targets),
            reasoning=reasoning,
        )

    def _fix_targets(self, ctx: ExploitContext) -> list[str]:
        out: list[str] = []
        if ctx.entry_point and ctx.entry_point != "unknown":
            out.append(f"entry:{ctx.entry_point}")
        if ctx.critical_step:
            out.append(f"critical_step:{ctx.critical_step}")
        if ctx.sink and ctx.sink != "unknown":
            out.append(f"sink:{ctx.sink}")
        for loc in ctx.locations[:3]:
            file_hint = str(loc.get("file", "")).strip()
            lines_hint = str(loc.get("lines", "")).strip()
            if file_hint:
                out.append(f"{file_hint}:{lines_hint}" if lines_hint else file_hint)
        return out or ["primary_location"]

    @staticmethod
    def _rank_exploit(et: ExploitType) -> int:
        order = (
            ExploitType.RCE,
            ExploitType.AUTH_BYPASS,
            ExploitType.DATA_LEAK,
            ExploitType.CSRF,
            ExploitType.MISCONFIG,
            ExploitType.OTHER,
        )
        try:
            return order.index(et)
        except ValueError:
            return 99

    @staticmethod
    def _infer_exploit_type_from_text(ctx: ExploitContext) -> ExploitType:
        """Severity from free text; RCE > AUTH_BYPASS > DATA_LEAK > MISCONFIG (by scan order)."""
        blob = f"{ctx.title} {ctx.evidence} {ctx.exploit} {ctx.critical_step}".lower()
        if any(
            k in blob
            for k in (
                "rce",
                "remote code",
                "code execution",
                "pickle",
                "deserializ",
                "command injection",
                "eval" + "(",
                "os.system",
                "subprocess",
            )
        ):
            return ExploitType.RCE
        if any(
            k in blob
            for k in (
                "auth bypass",
                "bypass authentication",
                "privilege",
                "idor",
                "broken access",
                "missing auth",
                "unauthorized",
            )
        ):
            return ExploitType.AUTH_BYPASS
        if any(
            k in blob
            for k in (
                "leak",
                "exposure",
                "disclosure",
                "sensitive data",
            )
        ):
            return ExploitType.DATA_LEAK
        if "csrf" in blob or "cross-site request" in blob:
            return ExploitType.CSRF
        if any(
            k in blob
            for k in (
                "misconfig",
                "cors",
                "tls",
                "ssl",
                "hardcoded",
            )
        ):
            return ExploitType.MISCONFIG
        return ExploitType.OTHER

    def _effective_exploit_type(self, ctx: ExploitContext) -> ExploitType:
        inferred = self._infer_exploit_type_from_text(ctx)
        a, b = inferred, ctx.exploit_type
        return a if self._rank_exploit(a) <= self._rank_exploit(b) else b

    def _pick_strategy(self, ctx: ExploitContext) -> FixStrategy:
        et = self._effective_exploit_type(ctx)
        title_l = (ctx.title or "").lower()
        ev_l = str(ctx.evidence or "").lower()
        blob_l = f"{title_l} {ev_l}"

        if "csrf" in blob_l or "cross-site request forgery" in blob_l:
            return FixStrategy.ADD_VALIDATION

        if "rate limit" in blob_l or "brute force" in blob_l or "throttle" in blob_l:
            return FixStrategy.ADD_RATE_LIMIT

        # Hardcoded secrets: always prefer externalization unless clearly RCE gadget (pickle/exec chain).
        if any(
            k in title_l
            for k in (
                "hardcoded",
                "secret",
                "api key",
                "api_key",
                "token in code",
                "credential",
            )
        ) or any(k in ev_l for k in ("secret", "token", "api_key", "password", "const ", "let ")):
            if "cors" not in title_l and et != ExploitType.RCE:
                return FixStrategy.CONFIG_EXTERNALIZATION

        if et == ExploitType.RCE:
            return FixStrategy.SANITIZE_INPUT

        cp = ctx.control_point

        if cp == ControlPoint.CONFIG or et == ExploitType.MISCONFIG:
            title_l = str(ctx.evidence or "").lower()
            if "cors" in title_l or any("cors" in str(loc).lower() for loc in ctx.locations):
                return FixStrategy.HARDEN_CONFIG
            return FixStrategy.CONFIG_EXTERNALIZATION

        if cp == ControlPoint.AUTH or et == ExploitType.AUTH_BYPASS:
            title_l = str(ctx.evidence or "").lower()
            if "owner" in title_l or "idor" in title_l or "object reference" in title_l:
                return FixStrategy.ADD_OWNERSHIP_CHECK
            return FixStrategy.ADD_AUTH_GUARD

        if et == ExploitType.CSRF:
            return FixStrategy.ADD_VALIDATION

        if cp == ControlPoint.OUTPUT:
            return FixStrategy.ENCODE_OUTPUT

        if cp == ControlPoint.INPUT:
            return FixStrategy.SANITIZE_INPUT

        if cp == ControlPoint.STATE:
            return FixStrategy.BREAK_DATA_FLOW

        if cp == ControlPoint.NETWORK:
            return FixStrategy.ENFORCE_HTTPS

        if et == ExploitType.DATA_LEAK:
            return FixStrategy.ADD_AUDIT_LOG

        return FixStrategy.ADD_VALIDATION

    def _explain(self, strategy: FixStrategy, ctx: ExploitContext, targets: list[str]) -> str:
        return (
            f"strategy={strategy.value} breaks path at control_point={ctx.control_point.value} "
            f"for exploit_type={ctx.exploit_type.value}; targets={targets[:5]}"
        )
