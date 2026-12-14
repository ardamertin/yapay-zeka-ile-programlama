// Modüller arası gezinme: bir modül, başka bir terminal modülünü açmak için bu olayı yayar (Dashboard dinler).
export const OPEN_MODULE_EVENT = "fc:open-module";

export function openModule(id: string) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent(OPEN_MODULE_EVENT, { detail: id }));
}
