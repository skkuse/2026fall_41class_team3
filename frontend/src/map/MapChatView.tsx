import { MessageSquare, X } from "lucide-react";
import { useCallback, useState, type ReactNode } from "react";
import { Button } from "../components/ui/button";
import { cn } from "../lib/utils";
import CampusToggle from "./CampusToggle";
import MapContainer, { type MapHandle } from "./MapContainer";
import type { CampusId, LatLng, MapMarker } from "./types";

export type SendMessage = (message: string) => void | Promise<void>;

type MapChatViewProps = {
  /** activeTab === "map" */
  visible: boolean;
  campus: CampusId;
  onCampusChange: (campus: CampusId) => void;
  /** App(총괄)이 보관하는 장소 목록. applyMapArtifacts로 만든다. */
  mapMarkers: MapMarker[];
  /** 총괄의 보내기 함수. 지도 탭에서 보내므로 지도 중심을 location으로 넘긴다. */
  onSendMessage: (message: string, location?: LatLng) => void | Promise<void>;
  /** 총괄의 ChatPanel을 그린다. send는 location을 붙여 onSendMessage를 부른다. */
  renderChatPanel: (send: SendMessage) => ReactNode;
};

function initialChatOpen() {
  return !window.matchMedia("(max-width: 960px)").matches;
}

export default function MapChatView({
  visible,
  campus,
  onCampusChange,
  mapMarkers,
  onSendMessage,
  renderChatPanel,
}: MapChatViewProps) {
  const [mapHandle, setMapHandle] = useState<MapHandle | null>(null);
  const [chatOpen, setChatOpen] = useState(initialChatOpen);

  // 지도가 없으면 getCenter()가 undefined라서 location이 빠진다 (FR-MAP-02).
  const send = useCallback<SendMessage>(
    (message) => onSendMessage(message, mapHandle?.getCenter()),
    [mapHandle, onSendMessage],
  );

  return (
    <section
      className="relative isolate h-[calc(100vh-64px)] overflow-hidden max-[600px]:h-[calc(100vh-58px)]"
      aria-label="학교 주변 지도"
    >
      <MapContainer
        ref={setMapHandle}
        visible={visible}
        campus={campus}
        markers={mapMarkers}
        chatOpen={chatOpen}
      />

      <div
        className={cn(
          "pointer-events-none absolute top-4 right-4 left-4 z-10 flex",
          chatOpen && "min-[961px]:right-[392px]",
        )}
      >
        <div className="pointer-events-auto flex max-w-full flex-wrap items-center gap-x-3 gap-y-2 rounded-2xl bg-white/92 px-4 py-2.5 shadow-[0_4px_16px_rgba(22,56,44,0.14)] backdrop-blur-sm">
          <h2 className="m-0 text-[15px] font-semibold text-[#24332d]">
            학교 주변 지도
          </h2>
          <CampusToggle value={campus} onChange={onCampusChange} />
          {!chatOpen && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="cursor-pointer"
              aria-expanded={false}
              aria-controls="map-chat-panel"
              onClick={() => setChatOpen(true)}
            >
              <MessageSquare aria-hidden="true" />
              채팅 열기
            </Button>
          )}
        </div>
      </div>

      <aside
        id="map-chat-panel"
        className={cn(
          "absolute top-4 right-4 bottom-4 z-20 w-[min(360px,calc(100%-2rem))] flex-col overflow-hidden rounded-2xl bg-white/95 shadow-[0_6px_24px_rgba(22,56,44,0.18)] backdrop-blur-sm",
          chatOpen ? "flex" : "hidden",
        )}
        aria-label="지도 채팅"
      >
        <div className="flex items-center justify-between border-0 border-b border-solid border-border px-4 py-2">
          <h3 className="m-0 text-[14px] font-semibold text-[#24332d]">채팅</h3>
          <Button
            type="button"
            size="icon-sm"
            variant="ghost"
            className="cursor-pointer"
            aria-label="채팅 접기"
            aria-expanded={true}
            onClick={() => setChatOpen(false)}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
        <div className="min-h-0 flex-1">{renderChatPanel(send)}</div>
      </aside>
    </section>
  );
}
