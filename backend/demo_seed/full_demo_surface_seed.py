"""Seed UI-visible demo surfaces outside Brain.

Runs inside the backend container. It reads the same
``/tmp/full_demo_seed_payload.json`` used by ``full_demo_brain_seed.py``.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import text

from demo_seed.lib.db import get_session


def _payload() -> list[dict[str, Any]]:
    with open("/tmp/full_demo_seed_payload.json", encoding="utf-8") as handle:
        return json.load(handle)


def _category(doc_type: str | None) -> str:
    mapping = {
        "architecture": "Architecture",
        "compliance": "Compliance",
        "runbook": "Runbook",
        "policy": "Policy",
        "security": "Security",
        "design": "Architecture",
    }
    key = (doc_type or "Other").lower()
    return mapping.get(key, key.title())


def main() -> None:
    packs = _payload()
    with get_session() as db:
        uploader = db.execute(
            text("SELECT id FROM users WHERE email='demo.presenter@cognitivtrust.com' ORDER BY id LIMIT 1")
        ).scalar()

        for pack in packs:
            org_id = int(pack["org_id"])
            industry = pack["industry"]
            org_name = pack["org"].get("name") or industry

            project_id = db.execute(
                text("SELECT id FROM projects WHERE org_id=:org_id ORDER BY id LIMIT 1"),
                {"org_id": org_id},
            ).scalar()
            if project_id:
                db.execute(
                    text("UPDATE projects SET name=:name, updated_at=now() WHERE id=:project_id"),
                    {"name": f"{org_name} Demo", "project_id": project_id},
                )

            for repo in pack.get("repos") or []:
                full_name = f"jimil-ct/{industry}-{repo['name']}"
                external_id = hashlib.sha1(full_name.encode()).hexdigest()[:16]
                repo_id = db.execute(
                    text(
                        """
                        INSERT INTO org_repositories (
                            organization_id, provider, external_id, owner, name, full_name,
                            visibility, default_branch, status, settings, purposes,
                            last_synced, provider_metadata, created_at, updated_at
                        )
                        VALUES (
                            :org_id, 'github', CAST(:external_id AS varchar), 'jimil-ct',
                            CAST(:name AS varchar), CAST(:full_name AS varchar),
                            'private', 'main', 'active',
                            CAST(:settings AS json), CAST(:purposes AS json),
                            now(), CAST(:metadata AS json), now(), now()
                        )
                        ON CONFLICT (organization_id, provider, external_id) DO UPDATE SET
                            name=EXCLUDED.name,
                            full_name=EXCLUDED.full_name,
                            status='active',
                            settings=EXCLUDED.settings,
                            purposes=EXCLUDED.purposes,
                            last_synced=now(),
                            provider_metadata=EXCLUDED.provider_metadata,
                            updated_at=now()
                        RETURNING id
                        """
                    ),
                    {
                        "org_id": org_id,
                        "external_id": external_id,
                        "name": f"{industry}-{repo['name']}",
                        "full_name": full_name,
                        "settings": json.dumps({"demo_seed": True, "demo_industry": industry}),
                        "purposes": json.dumps(["demo", "governance", "brain"]),
                        "metadata": json.dumps(
                            {
                                "description": repo.get("description"),
                                "primary_initiative": repo.get("primary_initiative"),
                                "demo_seed": True,
                            }
                        ),
                    },
                ).scalar()
                if project_id and repo_id:
                    db.execute(
                        text(
                            """
                            INSERT INTO project_repositories (project_id, repo_id)
                            VALUES (:project_id, :repo_id)
                            ON CONFLICT DO NOTHING
                            """
                        ),
                        {"project_id": project_id, "repo_id": repo_id},
                    )

            for doc in pack.get("docs") or []:
                title = doc.get("title") or doc.get("id")
                doc_id = doc.get("id") or hashlib.sha1(str(title).encode()).hexdigest()[:12]
                content = (
                    f"{title}\n\nDemo document for {industry}. Related initiatives: "
                    f"{', '.join(doc.get('related_initiatives') or [])}. Owner: {doc.get('owner') or 'demo'}."
                )
                content_hash = hashlib.sha256(content.encode()).hexdigest()
                storage_path = f"demo://{industry}/documents/{doc_id}.md"
                db.execute(
                    text(
                        """
                        INSERT INTO org_documents (
                            org_id, filename, original_filename, category, content_type, size,
                            storage_path, uploaded_by, processed_at, content_hash, created_at, updated_at
                        )
                        SELECT :org_id, CAST(:filename AS varchar), CAST(:filename AS varchar),
                               CAST(:category AS varchar), 'text/markdown', :size,
                               CAST(:storage_path AS varchar), :uploaded_by, now(),
                               CAST(:content_hash AS varchar), now(), now()
                        WHERE NOT EXISTS (
                            SELECT 1 FROM org_documents
                            WHERE org_id=:org_id AND content_hash=CAST(:content_hash AS varchar)
                        )
                        """
                    ),
                    {
                        "org_id": org_id,
                        "filename": f"{title}.md",
                        "category": _category(doc.get("type")),
                        "size": len(content.encode()),
                        "storage_path": storage_path,
                        "uploaded_by": uploader,
                        "content_hash": content_hash,
                    },
                )
                if project_id:
                    exists = db.execute(
                        text(
                            """
                            SELECT id FROM project_external_links
                            WHERE org_id=:org_id AND project_id=:project_id AND url=:url
                            """
                        ),
                        {"org_id": org_id, "project_id": project_id, "url": storage_path},
                    ).scalar()
                    if not exists:
                        db.execute(
                            text(
                                """
                                INSERT INTO project_external_links (
                                    project_id, org_id, name, url, doc_type, created_by, created_at, updated_at
                                )
                                VALUES (
                                    :project_id, :org_id, CAST(:name AS varchar), :url,
                                    CAST(:doc_type AS varchar), :created_by, now(), now()
                                )
                                """
                            ),
                            {
                                "project_id": project_id,
                                "org_id": org_id,
                                "name": title,
                                "url": storage_path,
                                "doc_type": _category(doc.get("type")),
                                "created_by": uploader,
                            },
                        )

            events: list[tuple[str, str, str, dict[str, Any]]] = []
            for repo in (pack.get("repos") or [])[:3]:
                events.append(
                    (
                        "github",
                        "pull_request",
                        f"{industry}-{repo['name']}-pr",
                        {
                            "repo": f"jimil-ct/{industry}-{repo['name']}",
                            "action": "opened",
                            "demo_seed": True,
                        },
                    )
                )
            for ticket in (pack.get("tickets") or [])[:2]:
                key = ticket.get("key") or ticket.get("id") or "DEMO"
                events.append(
                    (
                        "linear",
                        "issue.updated",
                        f"{industry}-{key}",
                        {"key": key, "title": ticket.get("title"), "demo_seed": True},
                    )
                )
            for doc in (pack.get("docs") or [])[:2]:
                events.append(
                    (
                        "notion",
                        "page.updated",
                        f"{industry}-{doc.get('id')}",
                        {"title": doc.get("title"), "demo_seed": True},
                    )
                )
            events.append(
                (
                    "slack",
                    "message.posted",
                    f"{industry}-demo-slack",
                    {"text": f"{org_name} demo governance activity", "demo_seed": True},
                )
            )

            for source, event_type, external_id, payload in events:
                payload_json = json.dumps(payload, sort_keys=True)
                payload_hash = hashlib.sha256(
                    f"{org_id}:{source}:{external_id}:{payload_json}".encode()
                ).hexdigest()
                db.execute(
                    text(
                        """
                        INSERT INTO webhook_events (
                            org_id, source, event_type, payload_hash, status,
                            processed_at, created_at, category, external_id,
                            metadata_payload, raw_payload
                        )
                        SELECT :org_id, CAST(:source AS varchar), CAST(:event_type AS varchar),
                               CAST(:payload_hash AS varchar), 'processed',
                               now(), now(), 'demo', CAST(:external_id AS varchar),
                               CAST(:payload AS json), CAST(:payload AS json)
                        WHERE NOT EXISTS (
                            SELECT 1 FROM webhook_events
                            WHERE org_id=:org_id AND payload_hash=CAST(:payload_hash AS varchar)
                        )
                        """
                    ),
                    {
                        "org_id": org_id,
                        "source": source,
                        "event_type": event_type,
                        "payload_hash": payload_hash,
                        "external_id": external_id,
                        "payload": payload_json,
                    },
                )

        demo_user = db.execute(
            text("SELECT id FROM users WHERE email='demo.presenter@cognitivtrust.com' ORDER BY id LIMIT 1")
        ).scalar()
        if demo_user:
            for pack in packs:
                org_id = int(pack["org_id"])
                for repo_id in db.execute(
                    text("SELECT id FROM org_repositories WHERE organization_id=:org_id"),
                    {"org_id": org_id},
                ).scalars():
                    db.execute(
                        text(
                            """
                            INSERT INTO user_repo_acl (
                                org_id, user_id, repo_id, permission_level, granted_by, granted_at, revoked_at
                            )
                            VALUES (:org_id, :user_id, :repo_id, 'write', :user_id, now(), NULL)
                            ON CONFLICT (org_id, user_id, repo_id) DO UPDATE SET
                                permission_level='write',
                                revoked_at=NULL,
                                granted_at=now()
                            """
                        ),
                        {"org_id": org_id, "user_id": demo_user, "repo_id": repo_id},
                    )

        db.commit()

    print(f"Seeded UI demo surfaces for {len(packs)} orgs.")


if __name__ == "__main__":
    main()
