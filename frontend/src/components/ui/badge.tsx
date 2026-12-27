import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export function Badge({ className, ...props }: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded border border-stone-700 bg-stone-800/70 px-1.5 py-0.5 text-[10px] font-medium text-stone-300",
        className,
      )}
      {...props}
    />
  );
}
