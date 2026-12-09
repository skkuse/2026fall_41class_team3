// 임시 개발용 화면. 총괄 FE의 App 상태(campus, mapMarkers, 메시지)와 ChatPanel이
// 들어오기 전까지 그 역할을 대신한다. 총괄과 연결하면 이 폴더를 지운다 (계획 6절 5단계).
import { useState, type Dispatch, type SetStateAction } from "react";
import { applyMapArtifacts } from "../artifacts";
import MapChatView from "../MapChatView";
import { mockPresets } from "../mockArtifacts";
import type { CampusId, LatLng, MapMarker } from "../types";
import DevChatPanel, { type DevChatMessage } from "./DevChatPanel";
import {
  chatErrorMessage,
  describeArtifacts,
  isConversationNotFound,
  postChat,
} from "../../chat/api";

type MapDevHarnessProps = {
  visible: boolean;
  campus: CampusId;
  onCampusChange: (campus: CampusId) => void;
  userId: number | null;
  mapMarkers: MapMarker[];
  onMapMarkersChange: Dispatch<SetStateAction<MapMarker[]>>;
  placeToOpen?: { id: string };
  onRequireLogin: () => void;
};

const devButton =
  "cursor-pointer rounded-md border border-solid border-border bg-white px-2.5 py-1.5 text-left text-[12px] text-[#24332d] hover:bg-secondary";

export default function MapDevHarness({
  visible,
  campus,
  onCampusChange,
  userId,
  onRequireLogin,
  mapMarkers,
  onMapMarkersChange: setMapMarkers,
  placeToOpen,
}: MapDevHarnessProps) {
  const [lastMock, setLastMock] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<DevChatMessage[]>([]);
  const [sending, setSending] = useState(false);
  const [owner, setOwner] = useState(userId);

  function resetConversation() {
    setConversationId(null);
    setMessages([]);
    // 이전 대화의 마커는 복원되지 않으므로 함께 비운다 (총괄에게 제안한 방식, 계획 T13)
    setMapMarkers([]);
  }

  // 로그아웃·계정 전환이면 대화와 마커를 버린다 (총괄FE참고사항 2절, liked_by_me가 달라짐).
  // 비로그인으로 대화하다 로그인한 경우는 그대로 둔다.
  if (owner !== userId) {
    setOwner(userId);
    if (owner !== null) {
      setConversationId(null);
      setMessages([]);
    }
  }

  // 총괄의 handleSendMessage 역할. 지도 탭에서 보내므로 location이 붙어 온다.
  async function handleSendMessage(message: string, location?: LatLng) {
    const sentCampus = campus; // 응답 전에 토글이 바뀌어도 보낸 캠퍼스로 기록
    setSending(true);
    setMessages((prev) => [
      ...prev,
      {
        id: crypto.randomUUID(),
        role: "user",
        text: message,
        campus: sentCampus,
        location,
      },
    ]);
    try {
      const data = await postChat({
        message,
        campus: sentCampus,
        ...(location ? { location } : {}),
        ...(conversationId ? { conversation_id: conversationId } : {}),
      });
      setConversationId(data.conversation_id);
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "agent",
          text: data.reply,
          artifacts: describeArtifacts(data.artifacts),
        },
      ]);
      setMapMarkers((prev) =>
        applyMapArtifacts(prev, data.artifacts, sentCampus),
      );
    } catch (error) {
      if (isConversationNotFound(error)) setConversationId(null);
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "error",
          text: chatErrorMessage(error),
        },
      ]);
    } finally {
      setSending(false);
    }
  }

  return (
    <MapChatView
      visible={visible}
      campus={campus}
      onCampusChange={onCampusChange}
      mapMarkers={mapMarkers}
      placeToOpen={placeToOpen}
      onMapMarkersChange={setMapMarkers}
      userId={userId}
      onRequireLogin={onRequireLogin}
      onSendMessage={handleSendMessage}
      renderChatPanel={(send) =>
        !import.meta.env.DEV ? (
          <p className="m-0 p-4 text-[13px] text-muted-foreground">
            채팅 패널 자리입니다. 총괄 FE의 ChatPanel이 이곳에 들어옵니다.
          </p>
        ) : (
          <DevChatPanel
            messages={messages}
            sending={sending}
            conversationId={conversationId}
            send={send}
            onNewConversation={resetConversation}
            tools={
              <section className="grid gap-2" aria-label="개발용 mock 응답">
                {mockPresets.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    className={devButton}
                    onClick={() => {
                      setMapMarkers((prev) =>
                        applyMapArtifacts(
                          prev,
                          preset.artifacts,
                          preset.campus,
                        ),
                      );
                      setLastMock(preset.label);
                    }}
                  >
                    <strong>{preset.label}</strong>
                    <span className="block text-muted-foreground">
                      {preset.description}
                    </span>
                  </button>
                ))}
                <p className="m-0 text-[12px] text-[#24332d]" role="status">
                  {lastMock
                    ? `마지막 적용: ${lastMock} → 마커 ${mapMarkers.length}개`
                    : "mock 장소는 모두 자연과학캠퍼스 주변입니다."}
                </p>
              </section>
            }
          />
        )
      }
    />
  );
}
