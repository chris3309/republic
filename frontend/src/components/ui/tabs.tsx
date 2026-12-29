"use client";

import { cn } from "@/lib/utils";

export function Tabs<T extends string>({
  value,
  onChange,
  items,
}: {
  value: T;
  onChange: (v: T) => void;
  items: { value: T; label: string }[];
}) {
  return (
    <div role="tablist" className="grid grid-cols-4 gap-x-1 border-b border-stone-800 px-2">
      {items.map((it) => (
        <button
          key={it.value}
          role="tab"
          aria-selected={value === it.value}
          onClick={() => onChange(it.value)}
          className={cn(
            "-mb-px border-b-2 px-1.5 py-2 text-xs font-medium transition-colors",
            value === it.value
              ? "border-amber-200 text-stone-100"
              : "border-transparent text-stone-400 hover:text-stone-200",
          )}
        >
          {it.label}
        </button>
      ))}
    </div>
  );
}
