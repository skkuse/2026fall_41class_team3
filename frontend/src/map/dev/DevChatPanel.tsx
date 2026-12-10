import { Send } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "../../components/ui/button";
import { cn } from "../../lib/utils";
import type { SendMessage } from "../MapChatView";
import { MAX_MESSAGE_LEN } from "../../chat/api";

export type DevChatMessage = {
  id: string;
  role: "user" | "agent" | "error";
  text: string;
};

type DevChatPanelProps = {
  messages: DevChatMessage[];
  sending: boolean;
  send: SendMessage;
  onNewConversation: () => void;
  tools: ReactNode;
};

export default function DevChatPanel({
  messages,
  sending,
  send,
  onNewConversation,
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
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 justify-end px-3 pt-2">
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

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-4 py-3 [scrollbar-color:#bebeba_transparent] [scrollbar-width:thin]">
        {messages.length === 0 && (
          <div className="grid flex-1 place-items-center text-center">
            <div>
              <h4 className="m-0 text-lg font-semibold tracking-tight text-[#28463a]">
                안녕하세요, SKKU MATE예요!
              </h4>
              <p className="mb-0 mt-2 text-sm leading-6 text-[#706e6b]">
                지도에서 찾고 싶은 장소를 알려주세요.
              </p>
            </div>
          </div>
        )}
        <ol
          aria-label="지도 채팅 메시지"
          aria-live="polite"
          className="m-0 grid shrink-0 list-none gap-4 p-0"
        >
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
                  "m-0 max-w-[90%] text-sm leading-6 wrap-break-word whitespace-pre-wrap",
                  message.role === "user" &&
                    "rounded-[22px] bg-chat-accent px-3.5 py-2 text-white",
                  message.role === "agent" && "text-[#191d1b]",
                  message.role === "error" && "text-destructive",
                )}
                role={message.role === "error" ? "alert" : undefined}
              >
                {message.text}
              </p>
            </li>
          ))}
          {sending && (
            <li className="text-sm text-[#706e6b]" role="status">
              답변을 작성하고 있어요…
            </li>
          )}
        </ol>
        <div ref={endRef} />
      </div>

      <form
        className="mx-3 mb-3 grid shrink-0 gap-1 rounded-[18px] border border-solid border-[#d7d5d2] bg-white p-3 focus-within:border-chat-accent"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <div className="flex items-end gap-2">
          <textarea
            className="min-w-0 flex-1 resize-none appearance-none border-0 bg-transparent p-0 text-sm leading-6 [font-family:'Pretendard_Chat',sans-serif] outline-none placeholder:text-[#757371]"
            rows={2}
            value={draft}
            maxLength={MAX_MESSAGE_LEN}
            placeholder="근처에서 찾고 싶은 장소를 알려주세요."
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
          <button
            type="submit"
            aria-label="메시지 보내기"
            className="grid size-8 shrink-0 cursor-pointer place-items-center rounded-full border-0 bg-chat-accent text-white hover:bg-chat-accent-hover disabled:cursor-default disabled:opacity-55"
            disabled={!canSend}
          >
            <Send className="size-4" aria-hidden="true" />
          </button>
        </div>
        {tooLong && (
          <span className="text-[11px] text-destructive">
            {MAX_MESSAGE_LEN}자를 넘었어요 ({draft.length}자)
          </span>
        )}
      </form>

      {/* 개발용 mock 메뉴가 다시 필요하면 tools를 받아 이 블록을 복원한다.
      <details className="border-0 border-t border-solid border-border px-4 py-2 text-muted-foreground">
        <summary className="cursor-pointer text-[12px]">
          (개발용) mock 응답 적용
        </summary>
        <div className="mt-2 max-h-56 overflow-y-auto">{tools}</div>
      </details>
      */}
    </div>
  );
}
