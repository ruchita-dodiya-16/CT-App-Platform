import React from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import ReadinessTab from "../components/readiness/ReadinessTab.jsx";
import { Button } from "../components/ui/index.js";
import { usePermissionContext } from "../contexts/PermissionContext.jsx";

export default function ProjectReadinessPage() {
  const { projectId } = useParams();
  const navigate = useNavigate();
  const { orgContext } = usePermissionContext();

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wider text-text-3">Project</div>
          <h1 className="mt-1 text-2xl font-semibold text-text">Readiness</h1>
        </div>
        <Button variant="secondary" onClick={() => navigate(`/projects/${projectId}`)}>
          <ArrowLeft size={14} />
          Back to project
        </Button>
      </div>
      <ReadinessTab projectId={projectId} orgId={orgContext?.orgId} />
    </div>
  );
}
