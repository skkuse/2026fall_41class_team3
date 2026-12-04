// 임시 개발용 화면. 총괄 FE의 App 상태(campus, mapMarkers, 메시지)와 ChatPanel이
// 들어오기 전까지 그 역할을 대신한다. 총괄과 연결하면 이 폴더를 지운다 (계획 6절 5단계).
import { useState } from "react";
import { useCampus } from "../campus";
import MapChatView from "../MapChatView";
import type { LatLng } from "../types";

type MapDevHarnessProps = {
  visible: boolean;
  /** 3단계(내 좋아요)에서 쓴다. */
  userId: number | null;
  /** 3단계(좋아요 401)에서 쓴다. */
  onRequireLogin: () => void;
};

type LastSend = { message: string; location?: LatLng };

export default function MapDevHarness({ visible }: MapDevHarnessProps) {
  const [campus, setCampus] = useCampus();
  const [lastSend, setLastSend] = useState<LastSend>();

  return (
    <MapChatView
      visible={visible}
      campus={campus}
      onCampusChange={setCampus}
      onSendMessage={(message, location) => setLastSend({ message, location })}
      renderChatPanel={(send) => (
        <div className="grid gap-3 p-4 text-[13px] text-muted-foreground">
          <p className="m-0">
            채팅 패널 자리입니다. 총괄 FE의 ChatPanel이 이곳에 들어옵니다.
          </p>
          <p className="m-0 text-[12px]">
            (개발용) 아래 버튼은 지도 탭에서 보낼 때 넘어갈 지도 중심을 보여
            줍니다.
          </p>
          <button
            type="button"
            className="cursor-pointer justify-self-start rounded-md border border-solid border-border bg-white px-3 py-1.5 text-[12px] text-[#24332d] hover:bg-secondary"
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
        </div>
      )}
    />
  );
}
