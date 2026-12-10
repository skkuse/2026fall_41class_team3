// 지도 탭 진입점 (App이 lazy로 불러옴). 예전에는 채팅 탭이 없어 따로 대화를 가졌으나,
// 지금은 App이 선택된 대화의 ChatPanel을 팝업 자리에 그리므로 값을 전달만 한다.
// 다음 단계(5번)에서 정식 이름으로 옮기고 이 폴더를 지운다.
import MapChatView, { type MapChatViewProps } from "../MapChatView";

export default function MapDevHarness(props: MapChatViewProps) {
  return <MapChatView {...props} />;
}
