import { ExternalLink, Heart } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { AppModal } from "../components/AppModal";
import { Button } from "../components/ui/button";
import {
  NativeSelect,
  NativeSelectOption,
} from "../components/ui/native-select";
import { CAMPUSES, getCampus } from "./campus";
import { cn } from "../lib/utils";
import { hasText, isKakaoPlaceUrl } from "./format";
import type { CampusId } from "./types";
import type { MyLikes } from "./useMyLikes";
import type { PlaceLikes } from "./usePlaceLike";

type MyLikesDialogProps = {
  campus: CampusId;
  myLikes: MyLikes;
  /** 장소 말풍선과 같은 좋아요 요청. 지도에 그 장소가 있으면 하트와 수도 함께 바뀐다. */
  like: PlaceLikes;
  onClose: () => void;
};

type Scope = "campus" | "all";

/**
 * 내 좋아요 목록 (지도FE참고사항 4.3). 메모(없으면 장소 주소)를 링크 문구로 쓰고 새 탭으로 연다.
 * 서버가 장소 이름·좌표를 저장하지 않아서 (FR-MAP-13) 지도에 표시하지는 않는다.
 * 하트로 좋아요를 취소하거나 다시 켤 수 있다. 취소한 장소는 창을 다시 열 때까지 흐리게 남는다.
 */
export default function MyLikesDialog({
  campus,
  myLikes,
  like,
  onClose,
}: MyLikesDialogProps) {
  const scopeId = useId();
  const [scope, setScope] = useState<Scope>("campus");
  const { load, status, items, likedCount, error, isCancelled } = myLikes;

  // 열 때마다 최신 목록을 받는다.
  useEffect(() => {
    load();
  }, [load]);

  const shown =
    scope === "campus" ? items.filter((item) => item.campus === campus) : items;

  return (
    <AppModal
      title="내 좋아요"
      description="메모(없으면 장소 주소)를 누르면 카카오맵이 새 탭으로 열려요. 하트로 좋아요를 취소하거나 다시 할 수 있어요."
      className="max-w-[min(440px,calc(100%-2rem))] gap-4 rounded-2xl p-6 text-[#111] [&_[data-slot=dialog-description]]:m-0"
      onClose={onClose}
    >
      <div className="flex items-center gap-2">
        <label
          htmlFor={scopeId}
          className="shrink-0 text-[13px] text-muted-foreground"
        >
          보기
        </label>
        <NativeSelect
          id={scopeId}
          size="sm"
          value={scope}
          onChange={(event) => setScope(event.target.value as Scope)}
        >
          <NativeSelectOption value="campus">
            {getCampus(campus).name}
          </NativeSelectOption>
          <NativeSelectOption value="all">전체 캠퍼스</NativeSelectOption>
        </NativeSelect>
      </div>

      {status === "loading" && (
        <p className="m-0 text-[13px] text-muted-foreground" role="status">
          불러오는 중입니다.
        </p>
      )}

      {status === "error" && (
        <div
          className="grid gap-2 rounded-md border border-solid border-calendar-border bg-white px-3 py-2.5 text-[0.84rem]"
          role="alert"
        >
          <p className="m-0">{error}</p>
          <Button
            type="button"
            size="sm"
            className="cursor-pointer justify-self-start"
            onClick={load}
          >
            다시 시도
          </Button>
        </div>
      )}

      {status === "ready" && shown.length === 0 && (
        <p className="m-0 text-[13px] text-muted-foreground">
          {scope === "campus"
            ? "이 캠퍼스에서 좋아요한 장소가 없어요."
            : "아직 좋아요한 장소가 없어요."}
        </p>
      )}

      {status === "ready" && shown.length > 0 && (
        <ul className="m-0 grid max-h-[50vh] list-none gap-1 overflow-y-auto p-0">
          {shown.map((item) => {
            const text = hasText(item.memo) ? item.memo : item.place_url;
            const liked = !isCancelled(item.place_id);
            const pending = like.isPending(item.place_id);
            const failed = like.feedbackOf(item.place_id);
            return (
              <li
                key={item.place_id}
                className="grid gap-0.5 rounded-md px-2 py-1 text-[13.5px] hover:bg-secondary"
              >
                <div className="flex items-center gap-2">
                  {isKakaoPlaceUrl(item.place_url) ? (
                    <a
                      className={cn(
                        "inline-flex min-w-0 flex-1 items-center gap-1 no-underline hover:underline",
                        liked ? "text-primary" : "text-muted-foreground",
                      )}
                      href={item.place_url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <span className="truncate">{text}</span>
                      <ExternalLink
                        className="size-3.5 shrink-0"
                        aria-hidden="true"
                      />
                    </a>
                  ) : (
                    <span
                      className={cn(
                        "min-w-0 flex-1 truncate",
                        !liked && "text-muted-foreground",
                      )}
                    >
                      {text}
                    </span>
                  )}
                  {scope === "all" && (
                    <span className="shrink-0 rounded-full bg-secondary px-2 py-0.5 text-[11.5px] text-muted-foreground">
                      {CAMPUSES.find(({ id }) => id === item.campus)?.name ??
                        item.campus}
                    </span>
                  )}
                  {/* 다시 켤 때는 원래 메모를 함께 보낸다 (생략하면 메모 없이 저장됨). */}
                  <Button
                    type="button"
                    size="icon-sm"
                    variant="ghost"
                    className="shrink-0 cursor-pointer"
                    aria-pressed={liked}
                    aria-label={`${liked ? "좋아요 취소" : "다시 좋아요"}: ${text}`}
                    title={liked ? "좋아요 취소" : "다시 좋아요"}
                    disabled={pending}
                    onClick={() =>
                      liked
                        ? like.unlike(item)
                        : like.like(item, item.memo ?? "")
                    }
                  >
                    <Heart
                      className={
                        liked
                          ? "fill-destructive text-destructive"
                          : "text-muted-foreground"
                      }
                      aria-hidden="true"
                    />
                  </Button>
                </div>
                {failed?.kind === "error" && (
                  <p className="m-0 text-[12px] text-destructive" role="alert">
                    {failed.text}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {status === "ready" && (
        <p className="m-0 text-[12px] text-muted-foreground">
          전체 {likedCount}곳 저장됨 (최대 100곳)
        </p>
      )}
    </AppModal>
  );
}
