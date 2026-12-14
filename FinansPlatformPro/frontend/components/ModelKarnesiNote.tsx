"use client";

import { ClipboardCheck } from "lucide-react";
import { openModule } from "@/lib/navigation";

/** Model çıktılarının yanında: bunların deneysel olduğunu ve ölçülmüş isabetin nerede görüleceğini söyler. */
export function ModelKarnesiNote({ className = "" }: { className?: string }) {
  return (
    <p className={`flex flex-wrap items-center gap-1 text-[11px] leading-relaxed text-slate-500 ${className}`}>
      <ClipboardCheck className="size-3.5 shrink-0 text-slate-500" />
      Deneysel model sinyalidir; geçmişte ne kadar isabetli olduğunu
      <button type="button" className="font-semibold text-electric underline-offset-2 hover:underline" onClick={() => openModule("model-karnesi")}>
        Model Karnesi
      </button>
      ekranında görebilirsin.
    </p>
  );
}
