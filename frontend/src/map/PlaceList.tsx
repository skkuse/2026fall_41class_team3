import { ChevronDown, ChevronUp, Heart, LocateFixed } from "lucide-react";
import { useState } from "react";
import { Button } from "../components/ui/button";
import { cn } from "../lib/utils";
import { formatDistance, shortCategory } from "./format";
import type { MapMarker } from "./types";

type PlaceListProps = {
  /** 현재 캠퍼스의 장소. 서버가 정한 순서 그대로 보인다 (다시 정렬하지 않음). */
  places: MapMarker[];
  selectedId: string | null;
  onSelect: (placeId: string) => void;
  onShowAll: () => void;
  /** 다른 캠퍼스에서 검색해 지금은 숨긴 장소 수 */
  hiddenCount: number;
};

export default function PlaceList({
  places,
  selectedId,
  onSelect,
  onShowAll,
  hiddenCount,
}: PlaceListProps) {
  const [open, setOpen] = useState(true);

  return (
    <section
      className="absolute top-[84px] left-4 z-10 flex max-h-[calc(100%-100px)] w-[300px] flex-col overflow-hidden rounded-2xl bg-white/95 shadow-[0_4px_16px_rgba(22,56,44,0.14)] backdrop-blur-sm max-[600px]:top-auto max-[600px]:right-2 max-[600px]:bottom-2 max-[600px]:left-2 max-[600px]:max-h-[40%] max-[600px]:w-auto"
      aria-label="장소 목록"
    >
      <div className="flex items-center gap-1 px-3 py-2">
        <h3 className="m-0 flex-1 text-[14px] font-semibold text-[#24332d]">
          장소 {places.length}곳
        </h3>
        {places.length > 1 && (
          <Button
            type="button"
            size="xs"
            variant="ghost"
            className="cursor-pointer text-[12px]"
            onClick={onShowAll}
          >
            <LocateFixed aria-hidden="true" />
            결과 전체 보기
          </Button>
        )}
        <Button
          type="button"
          size="icon-sm"
          variant="ghost"
          className="cursor-pointer"
          aria-label={open ? "장소 목록 접기" : "장소 목록 펼치기"}
          aria-expanded={open}
          aria-controls="map-place-list"
          onClick={() => setOpen((value) => !value)}
        >
          {open ? (
            <ChevronUp aria-hidden="true" />
          ) : (
            <ChevronDown aria-hidden="true" />
          )}
        </Button>
      </div>

      <div
        id="map-place-list"
        className={cn(
          "min-h-0 flex-col overflow-y-auto border-0 border-t border-solid border-border",
          open ? "flex" : "hidden",
        )}
      >
        {places.length === 0 ? (
          <p className="m-0 px-4 py-3 text-[13px] text-muted-foreground">
            표시할 장소가 없어요. 채팅으로 주변 장소를 물어보세요.
          </p>
        ) : (
          <ol className="m-0 list-none p-1.5">
            {places.map((place) => {
              const category = shortCategory(place.category);
              const distance = formatDistance(place.distance_m);
              return (
                <li key={place.place_id}>
                  <button
                    type="button"
                    className={cn(
                      "grid w-full cursor-pointer gap-0.5 rounded-lg border-0 px-2.5 py-2 text-left text-[#24332d] transition-colors hover:bg-secondary",
                      place.place_id === selectedId
                        ? "bg-secondary"
                        : "bg-transparent",
                    )}
                    aria-current={
                      place.place_id === selectedId ? "true" : undefined
                    }
                    onClick={() => onSelect(place.place_id)}
                  >
                    <span className="flex items-center gap-1.5">
                      <span className="min-w-0 flex-1 truncate text-[13.5px] font-semibold">
                        {place.name}
                      </span>
                      {place.liked_by_me && (
                        <Heart
                          className="size-3.5 shrink-0 fill-destructive text-destructive"
                          aria-label="내가 좋아요한 장소"
                        />
                      )}
                    </span>
                    <span className="flex flex-wrap gap-x-2 text-[12px] text-muted-foreground">
                      {category && <span>{category}</span>}
                      {distance && <span>{distance}</span>}
                      {place.like_count !== null && (
                        <span>좋아요 {place.like_count}</span>
                      )}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        )}
        {hiddenCount > 0 && (
          <p className="m-0 border-0 border-t border-solid border-border px-4 py-2.5 text-[12px] text-muted-foreground">
            다른 캠퍼스 검색 결과 {hiddenCount}곳은 캠퍼스를 바꾸면 보여요.
          </p>
        )}
      </div>
    </section>
  );
}
