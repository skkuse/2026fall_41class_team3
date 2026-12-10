import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { ApiError } from "../lib/http";
import {
  deleteKeyword,
  getKeywords,
  getMyBoards,
  listBoards,
  saveMyBoards,
  type BoardItem,
  type BoardScope,
  type KeywordItem,
} from "./api";

/**
 * 계정 설정 창의 공지 알림 설정: 채팅으로 등록한 키워드 보기·삭제, 알림 받을 게시판 고르기.
 * 관심사(온보딩 키워드)는 계정 설정의 관심 키워드 칩으로 고르고, 둘을 합쳐 maxCount 개까지다.
 * 게시판 선택은 계정 설정의 저장 버튼을 누를 때 save() 로 함께 저장한다.
 */
export type NoticeSettingsState = {
  loaded: boolean;
  failed: boolean;
  maxCount: number;
  customKeywords: KeywordItem[];
  boards: BoardItem[];
  selected: number[];
  isDefault: boolean;
  dirty: boolean;
  removing: number | null;
  error: string;
  toggleBoard: (id: number) => void;
  removeKeyword: (item: KeywordItem) => Promise<void>;
  save: (signal: AbortSignal) => Promise<void>;
};

export function useNoticeSettings(
  enabled: boolean,
  onUnauthorized: () => void,
): NoticeSettingsState {
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const [maxCount, setMaxCount] = useState(10);
  const [customKeywords, setCustomKeywords] = useState<KeywordItem[]>([]);
  const [boards, setBoards] = useState<BoardItem[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [isDefault, setIsDefault] = useState(true);
  const [dirty, setDirty] = useState(false);
  const [removing, setRemoving] = useState<number | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    Promise.all([
      getKeywords(controller.signal),
      listBoards(controller.signal),
      getMyBoards(controller.signal),
    ])
      .then(([keywords, boardList, mine]) => {
        if (controller.signal.aborted) return;
        setMaxCount(keywords.max_count);
        setCustomKeywords(
          keywords.items.filter((item) => item.source === "custom"),
        );
        setBoards(boardList.items);
        setSelected(mine.board_ids);
        setIsDefault(mine.is_default);
        setLoaded(true);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) onUnauthorized();
        else setFailed(true);
      });
    return () => controller.abort();
  }, [enabled, onUnauthorized]);

  function toggleBoard(id: number) {
    setSelected((current) =>
      current.includes(id)
        ? current.filter((value) => value !== id)
        : [...current, id],
    );
    setDirty(true);
  }

  async function removeKeyword(item: KeywordItem) {
    if (removing !== null) return;
    setRemoving(item.id);
    setError("");
    try {
      await deleteKeyword(item.source, item.id);
      setCustomKeywords((current) =>
        current.filter((value) => value.id !== item.id),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
      else if (err instanceof ApiError && err.status === 404)
        setCustomKeywords((current) =>
          current.filter((value) => value.id !== item.id),
        );
      else setError("키워드를 삭제하지 못했습니다. 다시 시도해 주세요.");
    } finally {
      setRemoving(null);
    }
  }

  async function save(signal: AbortSignal) {
    if (!loaded || !dirty) return;
    const response = await saveMyBoards(selected, signal);
    setSelected(response.board_ids);
    setIsDefault(false);
    setDirty(false);
  }

  return {
    loaded,
    failed,
    maxCount,
    customKeywords,
    boards,
    selected,
    isDefault,
    dirty,
    removing,
    error,
    toggleBoard,
    removeKeyword,
    save,
  };
}

const scopeLabels: Record<BoardScope, string> = {
  school: "학교",
  faculty: "단과대학",
  dept: "학과·전공",
};
const scopeOrder: BoardScope[] = ["school", "faculty", "dept"];
const sectionLabel = "text-[0.85rem] font-[650]";

export function NoticeSettings({
  state,
  interestCount,
  disabled,
}: {
  state: NoticeSettingsState;
  interestCount: number;
  disabled: boolean;
}) {
  const [filter, setFilter] = useState("");
  const total = interestCount + state.customKeywords.length;

  const groups = useMemo(() => {
    const query = filter.trim().toLowerCase();
    const visible = state.boards.filter(
      (board) =>
        !query ||
        board.name.toLowerCase().includes(query) ||
        state.selected.includes(board.board_id),
    );
    return scopeOrder
      .map((scope) => ({
        scope,
        boards: visible
          .filter((board) => board.scope === scope)
          .sort(
            (a, b) =>
              Number(state.selected.includes(b.board_id)) -
              Number(state.selected.includes(a.board_id)),
          ),
      }))
      .filter((group) => group.boards.length > 0);
  }, [filter, state.boards, state.selected]);

  if (state.failed)
    return (
      <p className="m-0 text-[0.84rem] text-destructive" role="alert">
        공지 알림 설정을 불러오지 못했습니다.
      </p>
    );
  if (!state.loaded)
    return <p role="status">공지 알림 설정을 불러오는 중입니다.</p>;

  return (
    <div className="grid gap-4">
      <section className="grid gap-2" aria-label="채팅으로 등록한 키워드">
        <div className="flex items-baseline justify-between gap-2">
          <span className={sectionLabel}>채팅으로 등록한 키워드</span>
          <span
            className={`text-[0.8rem] tabular-nums ${total >= state.maxCount ? "text-destructive" : "text-[#555]"}`}
          >
            알림 키워드 {total}/{state.maxCount}
          </span>
        </div>
        {state.customKeywords.length === 0 ? (
          <p className="m-0 text-[0.8rem] text-[#666]">
            채팅에서 "장학 키워드 등록해줘"처럼 말하면 키워드를 더 등록할 수
            있어요.
          </p>
        ) : (
          <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
            {state.customKeywords.map((item) => (
              <li
                key={item.id}
                className="inline-flex h-8 items-center gap-1 rounded-md border border-solid border-input bg-white pr-1 pl-3 text-sm"
              >
                <span>{item.keyword}</span>
                <button
                  type="button"
                  className="grid size-6 cursor-pointer place-items-center rounded border-0 bg-transparent p-0 text-[#555] hover:bg-[#ececec] hover:text-[#111] disabled:cursor-default disabled:opacity-45"
                  aria-label={`${item.keyword} 키워드 삭제`}
                  disabled={disabled || state.removing !== null}
                  onClick={() => void state.removeKeyword(item)}
                >
                  <X className="size-3.5" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
        {state.error && (
          <p className="m-0 text-[0.8rem] text-destructive" role="alert">
            {state.error}
          </p>
        )}
      </section>

      <section className="grid gap-2" aria-label="알림 받을 게시판">
        <div className="flex items-baseline justify-between gap-2">
          <span className={sectionLabel}>알림 받을 게시판</span>
          <span className="text-[0.8rem] text-[#555] tabular-nums">
            {state.selected.length}개 선택
          </span>
        </div>
        <p className="m-0 text-[0.8rem] text-[#666]">
          {state.isDefault && !state.dirty
            ? "지금은 기본 설정(학교·내 단과대학·내 학과 게시판)으로 알림을 받고 있어요."
            : "고른 게시판에 키워드가 들어간 새 공지가 올라오면 메일로 알려 드려요."}
        </p>
        <input
          className="h-8 w-full min-w-0 rounded-md border border-solid border-input bg-white px-2.5 text-[0.84rem] [font-family:inherit] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring"
          type="search"
          placeholder="게시판 이름으로 찾기"
          aria-label="게시판 이름으로 찾기"
          value={filter}
          disabled={disabled}
          onChange={(event) => setFilter(event.target.value)}
        />
        <div className="max-h-[220px] overflow-auto rounded-md border border-solid border-input px-3 py-2">
          {groups.length === 0 ? (
            <p className="m-0 text-[0.8rem] text-[#666]">
              찾는 게시판이 없습니다.
            </p>
          ) : (
            groups.map((group) => (
              <fieldset
                key={group.scope}
                className="mx-0 mb-2 min-w-0 border-0 p-0 last:mb-0"
              >
                <legend className="mb-1 p-0 text-[0.78rem] font-[650] text-[#555]">
                  {scopeLabels[group.scope]}
                </legend>
                {group.boards.map((board) => (
                  <label
                    key={board.board_id}
                    className="flex cursor-pointer items-center gap-2 py-0.5 text-[0.84rem]"
                  >
                    <input
                      type="checkbox"
                      checked={state.selected.includes(board.board_id)}
                      disabled={disabled}
                      onChange={() => state.toggleBoard(board.board_id)}
                    />
                    <span className="truncate">{board.name}</span>
                  </label>
                ))}
              </fieldset>
            ))
          )}
        </div>
        {state.selected.length === 0 && (
          <p className="m-0 text-[0.8rem] text-destructive" role="alert">
            게시판을 1개 이상 골라 주세요.
          </p>
        )}
      </section>
    </div>
  );
}
