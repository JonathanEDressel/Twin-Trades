import * as React from 'react';
import { X } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * Modal dialog on the native <dialog> element: focus trap, Escape and an inert
 * page behind it come from the browser, with no injected <style> tags (the CSP
 * allows stylesheets from 'self' only).
 */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  className,
  dismissible = true,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: React.ReactNode;
  children?: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
  dismissible?: boolean;
}) {
  const ref = React.useRef<HTMLDialogElement>(null);
  const titleId = React.useId();

  React.useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) {
      if (typeof el.showModal === 'function') el.showModal();
      else el.setAttribute('open', '');
    } else if (!open && el.open) {
      if (typeof el.close === 'function') el.close();
      else el.removeAttribute('open');
    }
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      className={cn(
        'm-auto w-[min(32rem,calc(100vw-2rem))] rounded-lg border bg-background p-0 text-foreground shadow-lg',
        className,
      )}
      onCancel={(e) => {
        e.preventDefault();
        if (dismissible) onClose();
      }}
    >
      {open ? (
        <div className="flex max-h-[85vh] flex-col">
          <div className="flex items-start justify-between gap-4 border-b p-5">
            <div className="grid gap-1">
              <h2 id={titleId} className="text-lg font-semibold">{title}</h2>
              {description ? <div className="text-sm text-muted-foreground">{description}</div> : null}
            </div>
            {dismissible ? (
              <button type="button" aria-label="Close" className="rounded p-1 hover:bg-muted" onClick={onClose}>
                <X className="h-4 w-4" />
              </button>
            ) : null}
          </div>
          <div className="overflow-y-auto p-5">{children}</div>
          {footer ? <div className="flex justify-end gap-2 border-t p-4">{footer}</div> : null}
        </div>
      ) : null}
    </dialog>
  );
}
