import React from "react";
import { Inbox } from "lucide-react";
import Button from "./Button.jsx";

export default function EmptyState({
  icon: Icon = Inbox,
  title = "Nothing here yet",
  message,
  actionLabel,
  onAction,
  actionDisabled = false,
}) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-center">
      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-md bg-surface-2 text-text-3">
        <Icon size={28} />
      </div>
      <h3 className="text-base font-semibold text-text">{title}</h3>
      {message && <p className="mt-1 max-w-sm text-sm text-text-2">{message}</p>}
      {actionLabel && onAction && (
        <Button className="mt-4" onClick={onAction} disabled={actionDisabled}>
          {actionLabel}
        </Button>
      )}
    </div>
  );
}
