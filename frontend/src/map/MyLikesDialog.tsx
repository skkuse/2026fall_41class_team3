import { ExternalLink } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { AppModal } from "../components/AppModal";
import { Button } from "../components/ui/button";
import {
  NativeSelect,
  NativeSelectOption,
} from "../components/ui/native-select";
import { CAMPUSES, getCampus } from "./campus";
import { hasText, isKakaoPlaceUrl } from "./format";
import type { CampusId } from "./types";
import type { MyLikes } from "./useMyLikes";

type MyLikesDialogProps = {
  campus: CampusId;
  myLikes: MyLikes;
  onClose: () => void;
};

type Scope = "campus" | "all";

/**
 * 내 좋아요 목록 (지도FE참고사항 4.3). 메모(없으면 장소 주소)를 링크 문구로 쓰고 새 탭으로 연다.
 * 서버가 장소 이름·좌표를 저장하지 않아서 (FR-MAP-13) 지도에 표시하지는 않는다.
 */
export default function MyLikesDialog({
  campus,
  myLikes,
  onClose,
}: MyLikesDialogProps) {
  const scopeId = useId();
  const [scope, setScope] = useState<Scope>("campus");
  const { load, status, items, error } = myLikes;

  // 열 때마다 최신 목록을 받는다.
  useEffect(() => {
    load();
  }, [load]);

  const shown =
    scope === "campus" ? items.filter((item) => item.campus === campus) : items;

  return (
    <AppModal
      title="내 좋아요"
      description="메모(없으면 장소 주소)를 누르면 카카오맵이 새 탭으로 열려요."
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
            return (
              <li
                key={item.place_id}
                className="flex items-center gap-2 rounded-md px-2 py-1.5 text-[13.5px] hover:bg-secondary"
              >
                {isKakaoPlaceUrl(item.place_url) ? (
                  <a
                    className="inline-flex min-w-0 flex-1 items-center gap-1 text-primary no-underline hover:underline"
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
                  <span className="min-w-0 flex-1 truncate">{text}</span>
                )}
                {scope === "all" && (
                  <span className="shrink-0 rounded-full bg-secondary px-2 py-0.5 text-[11.5px] text-muted-foreground">
                    {CAMPUSES.find(({ id }) => id === item.campus)?.name ??
                      item.campus}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {status === "ready" && (
        <p className="m-0 text-[12px] text-muted-foreground">
          전체 {items.length}곳 저장됨 (최대 100곳)
        </p>
      )}
    </AppModal>
  );
}
