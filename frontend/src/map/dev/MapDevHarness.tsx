// 임시 개발용 화면. 총괄 FE의 App 상태(campus, mapMarkers, 메시지)와 ChatPanel이
// 들어오기 전까지 그 역할을 대신한다. 총괄과 연결하면 이 폴더를 지운다 (계획 6절 5단계).
import { useState } from "react";
import { applyMapArtifacts } from "../artifacts";
import { useCampus } from "../campus";
import MapChatView from "../MapChatView";
import { mockPresets } from "../mockArtifacts";
import type { LatLng, MapMarker } from "../types";

type MapDevHarnessProps = {
  visible: boolean;
  userId: number | null;
  onRequireLogin: () => void;
};

type LastSend = { message: string; location?: LatLng };

const devButton =
  "cursor-pointer rounded-md border border-solid border-border bg-white px-2.5 py-1.5 text-left text-[12px] text-[#24332d] hover:bg-secondary";

export default function MapDevHarness({
  visible,
  userId,
  onRequireLogin,
}: MapDevHarnessProps) {
  const [campus, setCampus] = useCampus();
  const [mapMarkers, setMapMarkers] = useState<MapMarker[]>([]);
  const [lastSend, setLastSend] = useState<LastSend>();
  const [lastMock, setLastMock] = useState("");

  return (
    <MapChatView
      visible={visible}
      campus={campus}
      onCampusChange={setCampus}
      mapMarkers={mapMarkers}
      onMapMarkersChange={setMapMarkers}
      userId={userId}
      onRequireLogin={onRequireLogin}
      onSendMessage={(message, location) => setLastSend({ message, location })}
      renderChatPanel={(send) => (
        <div className="grid h-full content-start gap-4 overflow-y-auto p-4 text-[13px] text-muted-foreground">
          <p className="m-0">
            채팅 패널 자리입니다. 총괄 FE의 ChatPanel이 이곳에 들어옵니다.
          </p>

          <section className="grid gap-2" aria-label="개발용 mock 응답">
            <h4 className="m-0 text-[12px] font-semibold text-[#24332d]">
              (개발용) mock 응답 적용
            </h4>
            {mockPresets.map((preset) => (
              <button
                key={preset.label}
                type="button"
                className={devButton}
                onClick={() => {
                  setMapMarkers((prev) =>
                    applyMapArtifacts(prev, preset.artifacts, preset.campus),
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
                ? `마지막 적용: ${lastMock} → 마커 ${mapMarkers.length}개 (${mapMarkers.map((marker) => marker.name).join(", ") || "없음"})`
                : "mock 장소는 모두 자연과학캠퍼스 주변입니다."}
            </p>
          </section>

          <section className="grid gap-2" aria-label="개발용 지도 중심 확인">
            <h4 className="m-0 text-[12px] font-semibold text-[#24332d]">
              (개발용) 보낼 때 넘어갈 지도 중심
            </h4>
            <button
              type="button"
              className={`${devButton} justify-self-start`}
              onClick={() => void send("(개발용 시험 전송)")}
            >
              지도 중심 확인
            </button>
            {lastSend && (
              <p className="m-0 text-[12px] text-[#24332d]" role="status">
                location:{" "}
                {lastSend.location
                  ? `${lastSend.location.lat.toFixed(6)}, ${lastSend.location.lng.toFixed(6)}`
                  : "없음 (지도가 아직 없음)"}
              </p>
            )}
          </section>
        </div>
      )}
    />
  );
}
