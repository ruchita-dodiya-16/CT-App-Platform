import React from "react";
import { Check } from "lucide-react";

/**
 * Themed checkbox that renders entirely within the app's dark theme.
 * Replaces native <input type="checkbox"> which can look inconsistent.
 */
export default function Checkbox({
  checked,
  onChange,
  id,
  disabled,
  label,
  description,
  className = "",
}) {
  function handleClick() {
    if (disabled) return;
    if (onChange) onChange({ target: { checked: !checked } });
  }

  return (
    <label
      htmlFor={id}
      className={`inline-flex items-start gap-2.5 ${disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"} ${className}`}
      onClick={(e) => {
        if (e.target.tagName !== "INPUT") {
          e.preventDefault();
          handleClick();
        }
      }}
    >
      <span
        className={`mt-0.5 flex h-4.5 w-4.5 shrink-0 items-center justify-center rounded border transition-colors ${
          checked
            ? "border-accent bg-accent text-white"
            : "border-border bg-bg hover:border-border-hover"
        } ${disabled ? "" : "cursor-pointer"}`}
        style={{ height: 18, width: 18, minWidth: 18 }}
      >
        {checked && <Check size={12} strokeWidth={3} />}
      </span>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={() => handleClick()}
        className="sr-only"
        tabIndex={-1}
      />
      {(label || description) && (
        <span className="select-none">
          {label && <span className="text-sm text-text">{label}</span>}
          {description && (
            <span className="block text-xs text-text-3 mt-0.5">{description}</span>
          )}
        </span>
      )}
    </label>
  );
}
