import React from "react";

export default function Tabs({ tabs, active, onChange }) {
  return (
    <div className="flex gap-1 border-b border-border">
      {tabs.map((tab) => (
        <button
          key={tab.id}
          onClick={() => onChange(tab.id)}
          className={`relative px-4 py-2.5 text-sm font-medium transition-colors ${
            active === tab.id
              ? "text-accent-2"
              : "text-text-3 hover:text-text-2"
          }`}
        >
          {tab.label}
          {active === tab.id && (
            <span className="absolute inset-x-0 -bottom-px h-0.5 bg-accent-2 rounded-full" />
          )}
        </button>
      ))}
    </div>
  );
}
