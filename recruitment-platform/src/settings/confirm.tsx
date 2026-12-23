"use client";

import { Button, Dialog, DialogContent } from "@hirevion/ui";

/** Asks before something people will notice: what happens, a way back, and a button that says
 * what it does. */
export function Confirm({
  title,
  lead,
  keep,
  action,
  pending,
  onClose,
  onConfirm,
}: {
  title: string;
  lead: string;
  keep: string;
  action: string;
  pending: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent title={title} description={lead} closeLabel={keep}>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            {keep}
          </Button>
          <Button variant="danger" disabled={pending} onClick={onConfirm}>
            {action}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
