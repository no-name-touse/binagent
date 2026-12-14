import { useEffect, useId, useRef, useState } from "react";
import { ChevronDown, Check } from "lucide-react";
import type { AspectRatio } from "./types";

const ratios: {
  value: AspectRatio;
  title: string;
  width: number;
  height: number;
}[] = [
  { value: "1:1", title: "方形", width: 22, height: 22 },
  { value: "16:9", title: "横屏", width: 30, height: 17 },
  { value: "9:16", title: "竖屏", width: 17, height: 30 },
  { value: "4:3", title: "横向", width: 28, height: 21 },
  { value: "3:4", title: "纵向", width: 21, height: 28 },
];

export default function RatioPicker({
  value,
  disabled,
  onChange,
  allowed,
}: {
  value: AspectRatio;
  disabled: boolean;
  onChange: (ratio: AspectRatio) => void;
  allowed?: AspectRatio[];
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const id = useId();
  const selected = ratios.find((ratio) => ratio.value === value)!;
  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLInputElement>("input:checked")?.focus();
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  return (
    <div
      className="ratio-picker"
      ref={root}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          setOpen(false);
          trigger.current?.focus();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="ratio-trigger"
        aria-label={`画面比例 ${value}`}
        aria-expanded={open && !disabled}
        aria-controls={id}
        disabled={disabled}
        onClick={() => setOpen(!open)}
      >
        <span
          className="ratio-mini"
          style={{ width: selected.width * 0.6, height: selected.height * 0.6 }}
        />
        <span>{value}</span>
        <ChevronDown size={13} />
      </button>
      {open && !disabled && (
        <div id={id} className="ratio-panel">
          <div className="ratio-panel-heading">
            <strong>画面比例</strong>
            <span>选择适合画面的构图</span>
          </div>
          <div
            className="ratio-options"
            role="radiogroup"
            aria-label="画面比例"
          >
            {ratios
              .filter((ratio) => !allowed || allowed.includes(ratio.value))
              .map((ratio) => (
                <label
                  key={ratio.value}
                  className={value === ratio.value ? "is-selected" : ""}
                >
                  <input
                    type="radio"
                    name={`aspect-${id}`}
                    value={ratio.value}
                    checked={value === ratio.value}
                    onChange={() => {
                      onChange(ratio.value);
                      setOpen(false);
                      trigger.current?.focus();
                    }}
                  />
                  <span className="ratio-preview">
                    <span
                      style={{ width: ratio.width, height: ratio.height }}
                    />
                  </span>
                  <strong>{ratio.value}</strong>
                  <small>{ratio.title}</small>
                  {value === ratio.value && (
                    <Check className="ratio-check" size={12} />
                  )}
                </label>
              ))}
          </div>
        </div>
      )}
    </div>
  );
}
