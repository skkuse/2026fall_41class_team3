import { Heart, MessageSquare, X } from "lucide-react";
import {
  useCallback,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";
import { Button } from "../components/ui/button";
import { cn } from "../lib/utils";
import CampusToggle from "./CampusToggle";
import MapContainer, { type MapHandle } from "./MapContainer";
import MyLikesDialog from "./MyLikesDialog";
import type { CampusId, LatLng, MapMarker } from "./types";
import { useMyLikes } from "./useMyLikes";
import { usePlaceLike } from "./usePlaceLike";

export type SendMessage = (message: string) => void | Promise<void>;

type MapChatViewProps = {
  /** activeTab === "map" */
  visible: boolean;
  campus: CampusId;
  onCampusChange: (campus: CampusId) => void;
  /** App(총괄)이 보관하는 장소 목록. applyMapArtifacts로 만든다. */
  mapMarkers: MapMarker[];
  placeToOpen?: { id: string };
  /** App(총괄)의 setMapMarkers. 좋아요 응답에 맞춰 하트와 좋아요 수를 고친다. */
  onMapMarkersChange: Dispatch<SetStateAction<MapMarker[]>>;
  /** 로그인 사용자 id. 바뀌면 내 좋아요 목록과 메모를 버린다. */
  userId: number | null;
  /** App의 requireLogin. 좋아요 API가 401이면 부른다. */
  onRequireLogin: () => void;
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
  placeToOpen,
  onMapMarkersChange,
  userId,
  onRequireLogin,
  onSendMessage,
  renderChatPanel,
}: MapChatViewProps) {
  const [mapHandle, setMapHandle] = useState<MapHandle | null>(null);
  const [chatOpen, setChatOpen] = useState(
    () => Boolean(placeToOpen) || initialChatOpen(),
  );
  const [openedPlace, setOpenedPlace] = useState(placeToOpen);
  if (openedPlace !== placeToOpen) {
    setOpenedPlace(placeToOpen);
    if (placeToOpen) setChatOpen(true);
  }
  const [myLikesOpen, setMyLikesOpen] = useState(false);

  // 401: 내 좋아요 창을 닫고 로그인 창을 연다. 하트 상태는 바꾸지 않는다.
  const handleUnauthorized = useCallback(() => {
    setMyLikesOpen(false);
    onRequireLogin();
  }, [onRequireLogin]);
  const myLikes = useMyLikes(userId, handleUnauthorized);
  const like = usePlaceLike({
    onMarkersChange: onMapMarkersChange,
    onUnauthorized: handleUnauthorized,
    remember: myLikes.remember,
    forget: myLikes.forget,
  });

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
        placeToOpen={placeToOpen}
        chatOpen={chatOpen}
        like={like}
        myLikes={myLikes}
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
          {/* 디자인 명세서는 사이드바였지만 사이드바는 대화 내역 자리라 상단 막대에 둔다 (가정 A11). */}
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="cursor-pointer"
            aria-haspopup="dialog"
            onClick={() =>
              userId === null ? onRequireLogin() : setMyLikesOpen(true)
            }
          >
            <Heart aria-hidden="true" />내 좋아요
          </Button>
          <p className="m-0 text-[12px] text-muted-foreground">
            지도 가운데(+)가 원 안에 있을 때 그 근처에서 찾아요.
          </p>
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

      {myLikesOpen && userId !== null && (
        <MyLikesDialog
          campus={campus}
          myLikes={myLikes}
          like={like}
          onClose={() => {
            setMyLikesOpen(false);
            // 창에서 난 오류 문구가 나중에 장소 말풍선에 남지 않게 지운다.
            myLikes.items.forEach((item) => like.clearFeedback(item.place_id));
          }}
        />
      )}
    </section>
  );
}
