import { MapPin, Send } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { applyMapArtifacts } from "../map/artifacts";
import { CAMPUSES } from "../map/campus";
import type { CampusId, MapMarker } from "../map/types";
import {
  chatErrorMessage,
  getChatMessages,
  isConversationNotFound,
  MAX_MESSAGE_LEN,
  postChat,
} from "./api";

export type ChatMessage = {
  id: string;
  role: "user" | "agent";
  text: string;
  at: Date;
  places?: MapMarker[];
};

const timeLabel = new Intl.DateTimeFormat("ko-KR", { timeStyle: "short" });
const suggestedQuestions = [
  "근처 카페 추천해줘",
  "캠퍼스 근처 점심 먹을 곳 찾아줘",
];

type Props = {
  campus: CampusId;
  onCampusChange: (campus: CampusId) => void;
  visible: boolean;
  savedConversationId?: string;
  mapMessages?: ChatMessage[];
  onSendingChange: (sending: boolean) => void;
  onConversationSaved: (id: string) => void;
  onFirstMessage: (text: string) => void;
  /** 응답의 artifacts를 지도 마커에 반영한다 (campus는 보낸 시점의 값). */
  onMapArtifacts: (artifacts: unknown, campus: CampusId) => void;
  onOpenPlace: (
    place: MapMarker,
    results: MapMarker[],
    conversationId: string | undefined,
    messages: ChatMessage[],
  ) => void;
};

export default function ChatPanel({
  campus,
  onCampusChange,
  visible,
  savedConversationId,
  mapMessages,
  onSendingChange,
  onConversationSaved,
  onFirstMessage,
  onMapArtifacts,
  onOpenPlace,
}: Props) {
  // 로그아웃 등으로 이 대화가 사라진 뒤 도착한 응답은 지도에 반영하지 않는다.
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [localMessages, setMessages] = useState<ChatMessage[]>([]);
  const messages = useMemo(
    () =>
      mapMessages
        ? [...mapMessages, ...localMessages].sort(
            (a, b) => a.at.getTime() - b.at.getTime(),
          )
        : localMessages,
    [mapMessages, localMessages],
  );
  const [draft, setDraft] = useState("");
  const [conversationId, setConversationId] = useState(savedConversationId);
  const [historyLoaded, setHistoryLoaded] = useState(
    !savedConversationId || Boolean(mapMessages),
  );
  const [historyError, setHistoryError] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const thread = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const canSend = historyLoaded && !sending && draft.trim().length > 0;

  useEffect(() => {
    if (!visible || !savedConversationId || historyLoaded || historyError)
      return;
    const controller = new AbortController();
    getChatMessages(savedConversationId, controller.signal)
      .then(({ messages }) => {
        if (controller.signal.aborted) return;
        setMessages(
          messages.map((item) => ({
            id: String(item.id),
            role: item.role,
            text: item.content,
            at: new Date(item.created_at),
          })),
        );
        setHistoryLoaded(true);
      })
      .catch(() => {
        if (!controller.signal.aborted) setHistoryError(true);
      });
    return () => controller.abort();
  }, [visible, savedConversationId, historyLoaded, historyError]);

  useEffect(() => {
    if (visible && thread.current) {
      thread.current.scrollTop = thread.current.scrollHeight;
    }
  }, [visible, messages, sending, error, historyError]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSend) return;

    const text = draft.trim();
    if (messages.length === 0) onFirstMessage(text);
    setDraft("");
    setError("");
    setSending(true);
    onSendingChange(true);
    setMessages((current) => [
      ...current,
      { id: crypto.randomUUID(), role: "user", text, at: new Date() },
    ]);

    try {
      const response = await postChat({
        message: text,
        campus,
        conversation_id: conversationId,
      });
      setConversationId(response.conversation_id);
      onConversationSaved(response.conversation_id);
      setMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "agent",
          text: response.reply,
          at: new Date(),
          places: applyMapArtifacts([], response.artifacts, campus),
        },
      ]);
      if (mounted.current) onMapArtifacts(response.artifacts, campus);
    } catch (cause) {
      if (isConversationNotFound(cause)) setConversationId(undefined);
      setDraft((current) => current || text);
      setError(chatErrorMessage(cause));
    } finally {
      setSending(false);
      onSendingChange(false);
    }
  }

  return (
    <section className="flex h-[calc(100dvh-64px)] w-full flex-col pb-[clamp(16px,8vh,64px)] max-[600px]:h-[calc(100dvh-58px)]">
      <div
        ref={thread}
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain [scrollbar-color:#bebeba_transparent] [scrollbar-gutter:stable_both-edges] [scrollbar-width:thin]"
      >
        <div className="mx-auto flex min-h-full w-full max-w-[960px] flex-col px-[clamp(12px,5vw,40px)]">
          {historyLoaded && messages.length === 0 && (
            <div className="grid flex-1 place-items-center px-3 text-center">
              <div className="translate-y-[clamp(0px,calc(12dvh-46px),68px)]">
                <h1 className="m-0 text-[clamp(1.25rem,3vw,2rem)] font-semibold tracking-tight text-[#28463a]">
                  안녕하세요, SKKU MATE예요!
                </h1>
                <p className="mb-5 mt-2 text-sm leading-6 text-[#706e6b]">
                  오늘 학교생활에서 어떤 도움이 필요하세요?
                </p>
                <div
                  className="flex flex-wrap justify-center gap-2"
                  aria-label="예시 질문"
                >
                  {suggestedQuestions.map((question) => (
                    <button
                      key={question}
                      type="button"
                      onClick={() => {
                        setDraft(question);
                        composer.current?.focus();
                      }}
                      className="cursor-pointer rounded-full border border-[#dce7e1] bg-white px-3 py-2 text-xs text-[#34614f] hover:bg-[#f3f8f5]"
                    >
                      {question}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}
          <ol
            aria-label="채팅 메시지"
            aria-live="polite"
            className="m-0 shrink-0 list-none space-y-7 px-3 empty:p-0 sm:px-5 [&:not(:empty)]:py-6"
          >
            {messages.map(({ id, role, text, at, places }) => (
              <li
                key={id}
                className={
                  role === "user" ? "flex justify-end" : "text-[#191d1b]"
                }
              >
                {role === "user" ? (
                  <p className="m-0 max-w-[85%] rounded-[22px] bg-chat-accent px-3.5 py-2 text-sm leading-5 wrap-break-word whitespace-pre-wrap text-white">
                    {text}
                  </p>
                ) : (
                  <div className="max-w-full sm:max-w-[80%]">
                    <p className="m-0 text-[15px] leading-8 wrap-break-word whitespace-pre-wrap">
                      {text}
                    </p>
                    {places && places.length > 0 && (
                      <ul
                        aria-label="지도 검색 결과"
                        className="mt-3 grid list-none gap-2 p-0"
                      >
                        {places.map((place) => (
                          <li key={place.place_id}>
                            <button
                              type="button"
                              onClick={() =>
                                onOpenPlace(
                                  place,
                                  places,
                                  conversationId,
                                  messages,
                                )
                              }
                              className="flex w-full cursor-pointer items-center gap-2 rounded-lg border border-[#dae6df] bg-white px-3 py-2 text-left text-sm text-[#34614f] hover:bg-[#f3f8f5]"
                            >
                              <MapPin
                                className="size-4 shrink-0"
                                aria-hidden="true"
                              />
                              <span className="flex-1">{place.name}</span>
                              {place.distance_m !== null && (
                                <span className="shrink-0 text-xs">
                                  {place.distance_m}m
                                </span>
                              )}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                    <time
                      dateTime={at.toISOString()}
                      className="mt-4 block text-[11px] text-[#706e6b]"
                    >
                      {timeLabel.format(at)}
                    </time>
                  </div>
                )}
              </li>
            ))}
          </ol>
          {!historyLoaded &&
            (historyError ? (
              <div className="px-3 text-sm">
                <p role="alert" className="text-destructive">
                  이전 메시지를 불러오지 못했어요.
                </p>
                <button
                  type="button"
                  className="cursor-pointer rounded-md border-0 bg-[#f2f1ef] px-3 py-2"
                  onClick={() => setHistoryError(false)}
                >
                  다시 시도
                </button>
              </div>
            ) : (
              <p role="status" className="px-3 text-sm text-[#706e6b]">
                이전 메시지를 불러오는 중…
              </p>
            ))}
          {sending && (
            <p role="status" className="px-3 text-sm text-[#706e6b] sm:px-5">
              답변을 작성하고 있어요…
            </p>
          )}
          {error && (
            <p role="alert" className="px-3 text-sm text-destructive sm:px-5">
              {error}
            </p>
          )}
        </div>
      </div>

      <div className="mx-auto w-full max-w-[960px] shrink-0 px-[clamp(12px,5vw,40px)]">
        <form
          onSubmit={submit}
          className="grid shrink-0 gap-1 rounded-[18px] border border-[#d7d5d2] p-4 focus-within:border-chat-accent sm:px-5 sm:py-4"
        >
          <textarea
            ref={composer}
            rows={2}
            maxLength={MAX_MESSAGE_LEN}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (
                event.key === "Enter" &&
                !event.shiftKey &&
                !event.nativeEvent.isComposing
              ) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
            aria-label="채팅 메시지"
            placeholder="학교 생활에 대해 궁금한 것을 알려주세요."
            className="w-full resize-none appearance-none border-0 bg-transparent p-0 text-[15px] leading-7 [font-family:'Pretendard_Chat',sans-serif] outline-none placeholder:text-[#757371] sm:text-[17px]"
          />
          <div className="flex items-center justify-between gap-2">
            <div
              role="group"
              aria-label="캠퍼스"
              className="inline-flex gap-0.5 rounded-full border border-[#e5e3e0] bg-white p-0.5"
            >
              {CAMPUSES.map(({ id }) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={campus === id}
                  onClick={() => onCampusChange(id)}
                  className="min-h-8 cursor-pointer rounded-full border-0 bg-transparent px-2.5 text-xs font-medium whitespace-nowrap text-[#403e3c] hover:bg-[#f2f1ef] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chat-accent aria-pressed:bg-[#343331] aria-pressed:text-white"
                >
                  {id}
                </button>
              ))}
            </div>
            <button
              type="submit"
              disabled={!canSend}
              aria-label="메시지 보내기"
              className="grid size-9 shrink-0 cursor-pointer place-items-center rounded-full bg-chat-accent text-white hover:bg-chat-accent-hover disabled:cursor-default disabled:opacity-55"
            >
              <Send className="size-4" aria-hidden="true" />
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}
