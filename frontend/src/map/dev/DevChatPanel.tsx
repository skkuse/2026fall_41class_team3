// 임시 개발용 채팅 패널. 총괄 FE의 ChatPanel이 들어오면 이 폴더와 함께 지운다.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "../../components/ui/button";
import { cn } from "../../lib/utils";
import type { SendMessage } from "../MapChatView";
import type { CampusId, LatLng } from "../types";
import { MAX_MESSAGE_LEN } from "../../chat/api";

export type DevChatMessage =
  | {
      id: string;
      role: "user";
      text: string;
      campus: CampusId;
      location?: LatLng;
    }
  | { id: string; role: "agent"; text: string; artifacts: string }
  | { id: string; role: "error"; text: string };

type DevChatPanelProps = {
  messages: DevChatMessage[];
  sending: boolean;
  conversationId: string | null;
  send: SendMessage;
  onNewConversation: () => void;
  /** mock 버튼 등 개발용 도구. 접어서 아래에 둔다. */
  tools: ReactNode;
};

const formatLocation = (location?: LatLng) =>
  location ? `${location.lat.toFixed(6)}, ${location.lng.toFixed(6)}` : "없음";

export default function DevChatPanel({
  messages,
  sending,
  conversationId,
  send,
  onNewConversation,
  tools,
}: DevChatPanelProps) {
  const [draft, setDraft] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const text = draft.trim();
  const tooLong = draft.length > MAX_MESSAGE_LEN;
  const canSend = !sending && text !== "" && !tooLong;

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, sending]);

  function submit() {
    if (!canSend) return;
    setDraft("");
    void send(text);
  }

  return (
    <div className="flex h-full flex-col text-[13px]">
      <div className="flex items-center justify-between gap-2 border-0 border-b border-solid border-border bg-[#fff8e6] px-4 py-1.5 text-[11px] text-[#6b5a2a]">
        <span>
          개발용 실제 채팅 · 대화{" "}
          {conversationId ? conversationId.slice(0, 8) : "새로 시작"}
        </span>
        <Button
          type="button"
          size="xs"
          variant="outline"
          className="cursor-pointer"
          disabled={sending}
          onClick={onNewConversation}
        >
          새 대화
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {messages.length === 0 && (
          <p className="m-0 text-muted-foreground">
            예: "근처 김밥집 알려줘". 보낼 때 지금 지도 중심이 location으로 함께
            갑니다.
          </p>
        )}
        <ol className="m-0 grid list-none gap-2.5 p-0">
          {messages.map((message) => (
            <li
              key={message.id}
              className={cn(
                "grid gap-1",
                message.role === "user"
                  ? "justify-items-end"
                  : "justify-items-start",
              )}
            >
              <p
                className={cn(
                  "m-0 max-w-[90%] rounded-xl px-3 py-2 break-keep wrap-break-word whitespace-pre-wrap",
                  message.role === "user" && "bg-primary text-white",
                  message.role === "agent" && "bg-secondary text-[#24332d]",
                  message.role === "error" &&
                    "border border-solid border-destructive/40 bg-white text-destructive",
                )}
                role={message.role === "error" ? "alert" : undefined}
              >
                {message.text}
              </p>
              <span className="text-[11px] text-muted-foreground">
                {message.role === "user" &&
                  `campus ${message.campus} · location ${formatLocation(message.location)}`}
                {message.role === "agent" && message.artifacts}
              </span>
            </li>
          ))}
          {sending && (
            <li className="text-muted-foreground" role="status">
              답변을 기다리는 중… (최대 65초)
            </li>
          )}
        </ol>
        <div ref={endRef} />
      </div>

      <form
        className="grid gap-1.5 border-0 border-t border-solid border-border px-3 py-2.5"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <div className="flex items-end gap-2">
          <textarea
            className="min-h-9 flex-1 resize-none rounded-md border border-solid border-border bg-white px-2.5 py-2 font-[inherit] text-[13px] outline-none focus:border-primary"
            rows={2}
            value={draft}
            maxLength={MAX_MESSAGE_LEN}
            placeholder="메시지 입력 (Enter 보내기, Shift+Enter 줄 바꿈)"
            aria-label="메시지"
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              // 한글 조합 중 Enter는 글자 확정용이라 보내지 않는다.
              if (
                event.key === "Enter" &&
                !event.shiftKey &&
                !event.nativeEvent.isComposing
              ) {
                event.preventDefault();
                submit();
              }
            }}
          />
          <Button
            type="submit"
            size="sm"
            className="cursor-pointer"
            disabled={!canSend}
          >
            보내기
          </Button>
        </div>
        {tooLong && (
          <span className="text-[11px] text-destructive">
            {MAX_MESSAGE_LEN}자를 넘었어요 ({draft.length}자)
          </span>
        )}
      </form>

      <details className="border-0 border-t border-solid border-border px-4 py-2 text-muted-foreground">
        <summary className="cursor-pointer text-[12px]">
          (개발용) mock 응답 적용
        </summary>
        <div className="mt-2 max-h-56 overflow-y-auto">{tools}</div>
      </details>
    </div>
  );
}
