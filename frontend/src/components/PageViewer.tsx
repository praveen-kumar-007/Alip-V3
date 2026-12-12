import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { pageImageUrl } from "../api/client";
import * as ep from "../api/endpoints";
import { parseBox } from "../lib/format";
import { Empty, Loading } from "./ui";

export interface OverlayBox {
  id: number;
  wordBox: string | null;
  label: string;
  digit: boolean;
}

/**
 * Transparent rectangles over the page image. Each box is positioned from numbers parsed out of
 * "x,y,w,h" (fractions of the page); a box that does not parse is not drawn.
 */
export function SpanOverlay({ boxes, activeId, onHover }: { boxes: OverlayBox[]; activeId: number | null; onHover?: (id: number | null) => void }) {
  return (
    <div className="overlay" aria-hidden="true">
      {boxes.map((b) => {
        const box = parseBox(b.wordBox);
        if (!box) return null;
        return (
          <div
            key={b.id}
            className={`overlay-box${b.digit ? " overlay-digit" : ""}${activeId === b.id ? " overlay-active" : ""}`}
            style={{ left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%` }}
            onMouseEnter={() => onHover?.(b.id)}
            onMouseLeave={() => onHover?.(null)}
          />
        );
      })}
    </div>
  );
}

/**
 * The page as an image served by the API (cookie authentication; nothing is fetched from anywhere else).
 * `alt` always says FILE page, so a printed number can never be mistaken for it.
 */
export function PageViewer({
  pageId,
  filePage,
  boxes = [],
  activeBoxId = null,
  onHoverBox,
  compact,
}: {
  pageId: number | null;
  filePage: number | null;
  boxes?: OverlayBox[];
  activeBoxId?: number | null;
  onHoverBox?: (id: number | null) => void;
  compact?: boolean;
}) {
  const [failedFor, setFailedFor] = useState<number | null>(null);
  if (pageId == null) return <Empty>No page image: the page is not recorded for this entry.</Empty>;
  if (failedFor === pageId) return <Empty>The image of this page could not be loaded.</Empty>;
  return (
    <div className={`page-viewer${compact ? " page-viewer-compact" : ""}`}>
      <div className="page-frame">
        <img
          key={pageId}
          src={pageImageUrl(pageId)}
          alt={filePage != null ? `Scan of file page ${filePage}` : "Scan of the page"}
          onError={() => setFailedFor(pageId)}
          draggable={false}
        />
        <SpanOverlay boxes={boxes} activeId={activeBoxId} onHover={onHoverBox} />
      </div>
    </div>
  );
}

/** The image of a page known only by book and FILE page (the API serves images by page id). */
export function PageImageByRef({ bookId, filePage, compact }: { bookId: number | null; filePage: number | null; compact?: boolean }) {
  const pages = useQuery({ queryKey: ["book-pages", bookId], queryFn: () => ep.bookPages(bookId as number), enabled: bookId != null && filePage != null });
  if (bookId == null || filePage == null) return <Empty>Page not recorded, so there is no image to show.</Empty>;
  if (pages.isPending) return <Loading what="Loading page image" />;
  if (pages.isError) return <Empty>The page list of this book could not be loaded.</Empty>;
  const page = pages.data.find((p) => p.file_page === filePage);
  if (!page || !page.has_image) return <Empty>No image is stored for file page {filePage}.</Empty>;
  return <PageViewer pageId={page.id} filePage={filePage} compact={compact} />;
}
