import { useEffect, type RefObject } from "react";

// Kipli pencereler için odak tuzağı: Tab / Shift+Tab pencere içinde döner, kapanınca odak tetikleyen öğeye döner.

export const FOCUSABLE_SELECTOR = [
  "a[href]", "area[href]", "button:not([disabled])", "input:not([disabled]):not([type=hidden])", "select:not([disabled])",
  "textarea:not([disabled])", "iframe", "summary", "[contenteditable=true]", "[tabindex]:not([tabindex='-1'])",
].join(",");

/**
 * Tab tuşunda bir sonraki odak sırası. `current` -1 ise (odak kabın kendisinde ya da dışında) ilk/son öğeye gidilir.
 * Odaklanabilir öğe yoksa null (odak kapta kalır).
 */
export function nextFocusIndex(current: number, count: number, backwards: boolean): number | null {
  if (count <= 0) return null;
  if (current < 0) return backwards ? count - 1 : 0;
  return backwards ? (current - 1 + count) % count : (current + 1) % count;
}

function focusables(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (el) => !el.hasAttribute("inert") && el.getAttribute("aria-hidden") !== "true" && el.getClientRects().length > 0,
  );
}

/**
 * `containerRef` içindeki odağı hapseder. Dinleyici kabın kendisine (yerel olay) eklenir; böylece portal ile açılan iç içe
 * pencereler birbirinin Tab tuşunu yakalamaz. Kapanınca odak `returnFocusRef`e, yoksa açılıştaki etkin öğeye döner.
 */
export function useFocusTrap(containerRef: RefObject<HTMLElement | null>, returnFocusRef?: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (!container.contains(document.activeElement)) container.focus();

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Tab") return;
      const items = focusables(container);
      const index = items.indexOf(document.activeElement as HTMLElement);
      const next = nextFocusIndex(index, items.length, e.shiftKey);
      e.preventDefault();
      if (next !== null) items[next].focus();
    };
    // Odak bir şekilde dışarı kaçarsa (ör. fareyle arka plana tıklama) kaba geri alınır.
    const onFocusIn = (e: FocusEvent) => {
      if (e.target instanceof Node && !container.contains(e.target) && !isInsideNewerDialog(container, e.target)) {
        container.focus();
      }
    };
    container.addEventListener("keydown", onKeyDown);
    document.addEventListener("focusin", onFocusIn);
    return () => {
      container.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("focusin", onFocusIn);
      // Kapanış anındaki tetikleyici okunur (açılırken menü öğesi olabilir, kapanırken kalıcı düğme istenir).
      // eslint-disable-next-line react-hooks/exhaustive-deps
      const target = returnFocusRef?.current ?? opener;
      if (target && target.isConnected) target.focus();
    };
  }, [containerRef, returnFocusRef]);
}

/** Bu pencerenin üstünde açılmış başka bir kipli pencere (ör. profil resmi seçimi) odağı alabilir. */
function isInsideNewerDialog(container: HTMLElement, target: Node): boolean {
  const dialog = target instanceof Element ? target.closest("[aria-modal='true']") : null;
  return Boolean(dialog && dialog !== container && container.compareDocumentPosition(dialog) & Node.DOCUMENT_POSITION_FOLLOWING);
}
