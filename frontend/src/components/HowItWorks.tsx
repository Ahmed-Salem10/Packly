import * as Dialog from "@radix-ui/react-dialog";
import { useState } from "react";
import buyerPoster from "../assets/videos/buyer-guide.jpg";
import buyerVideo from "../assets/videos/buyer-guide.mp4";
import factoryPoster from "../assets/videos/factory-guide.jpg";
import factoryVideo from "../assets/videos/factory-guide.mp4";
import { track } from "../lib/analytics";
import { CloseIcon, PlayIcon } from "./icons";
import { Button } from "./ui";

const GUIDE = {
  buyer: { video: buyerVideo, poster: buyerPoster, text: "من أول طلب السعر لحد استلام أمر الشراء." },
  factory: { video: factoryVideo, poster: factoryPoster, text: "من تجهيز ملف المصنع لحد تنفيذ أمر الشراء." },
};

/** The guide of each side, in a window. The video is fetched when it is played. */
export function HowItWorks({ side, className }: { side: keyof typeof GUIDE; className?: string }) {
  const [failed, setFailed] = useState(false);
  const { video, poster, text } = GUIDE[side];
  return (
    <Dialog.Root onOpenChange={(open) => { setFailed(false); if (open) track("guide_opened", { side }); }}>
      <Dialog.Trigger asChild>
        {className ? (
          <button type="button" className={className}><PlayIcon size={18} />كيف يعمل Packly</button>
        ) : (
          <Button variant="secondary"><PlayIcon size={18} />كيف يعمل Packly</Button>
        )}
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-scrim/50" />
        <Dialog.Content className="fixed inset-x-0 top-1/2 z-50 mx-auto flex max-h-[90dvh] w-[min(60rem,calc(100%-2rem),calc((90dvh-7rem)*16/9))] min-w-[min(20rem,calc(100%-2rem))] -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-card border border-outline-variant bg-surface-lowest p-4 text-on-surface shadow-[var(--shadow-raised)] sm:p-5">
          <div className="flex items-start gap-3">
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <Dialog.Title className="text-title font-bold">كيف يعمل Packly</Dialog.Title>
              <Dialog.Description className="text-body-sm text-on-surface-variant">{text}</Dialog.Description>
            </div>
            <Dialog.Close aria-label="إغلاق" className="grid size-11 shrink-0 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low"><CloseIcon size={20} /></Dialog.Close>
          </div>
          {/* The words spoken are also written on the picture. */}
          {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
          <video
            controls
            playsInline
            preload="none"
            poster={poster}
            src={video}
            aria-label="فيديو: كيف يعمل Packly"
            onEnded={() => { track("guide_finished", { side }); }}
            onError={() => { setFailed(true); }}
            className="aspect-video w-full rounded-control bg-black"
          />
          {failed && <p role="alert" className="text-body-sm text-on-error-container">الفيديو ماشتغلش. اتأكد من الإنترنت، واقفل الشباك وافتحه تاني.</p>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
