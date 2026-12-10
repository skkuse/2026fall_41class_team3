import {
  Fragment,
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import LoadingIndicator from "./components/LoadingIndicator";
import { AppModal } from "./components/AppModal";
import { Button } from "./components/ui/button";
import {
  ChevronDown,
  GraduationCap,
  Info,
  MessageSquare,
  Plus,
  Pencil,
  Trash2,
  UserRoundCog,
} from "lucide-react";
import { LoginDialog, ProfileDialog } from "./auth/AuthDialogs";
import { departments, getSession, logout, type Session } from "./auth/api";
import { ApiError } from "./lib/http";
import CalendarLayout from "./calendar/CalendarLayout";
import { calendarPreview, softwareDepartment } from "./calendar/previewData";
import {
  deleteChatConversation,
  getChatConversations,
  isConversationNotFound,
  renameChatConversation
} from "./chat/api";
import ChatPanel from "./chat/ChatPanel";
import type { MapHandle } from "./map/MapContainer";
import type { MapMarker } from "./map/types";
import { applyMapArtifacts } from "./map/artifacts";
import { useCampus } from "./map/campus";
import { getCalendarReturn, returnKey } from "./calendar/googleReturn";

const CalendarPage = lazy(() => import("./calendar/CalendarPage"));
const MapDevHarness = lazy(() => import("./map/dev/MapDevHarness"));

const pageLoading = "h-[calc(100dvh-64px)] max-[600px]:h-[calc(100dvh-58px)]";

const loginButton =
  "min-w-[76px] cursor-pointer rounded-[5px] border-0 bg-[#18212d] px-3.5 py-2 text-[12px] text-white transition-colors duration-150 hover:bg-[#2b394a] disabled:opacity-60 max-[600px]:min-w-[66px]";
const brandIconColor = "text-[#53625d]";
const inactiveSidebarIconColor = "text-[#d7d9d8]";
const confirmationModal =
  "max-w-[min(420px,calc(100%-2rem))] gap-7 rounded-2xl p-[clamp(24px,6vw,32px)] text-[#111] [&_[data-slot=dialog-description]]:m-0";
const cancelButton =
  "bg-transparent text-neutral-600 hover:bg-icon-hover hover:text-neutral-800";

type ChatTab = {
  id: string;
  title?: string;
  savedId?: string;
  restoreId?: string;
  savedBy?: number;
  sending?: boolean;
};

const lastChatKey = (userId: number) => `skkumate.last-chat.${userId}`;

function readLastChat(userId: number) {
  try {
    return localStorage.getItem(lastChatKey(userId));
  } catch {
    return null;
  }
}

function writeLastChat(userId: number, conversationId?: string) {
  try {
    const key = lastChatKey(userId);
    if (conversationId) localStorage.setItem(key, conversationId);
    else localStorage.removeItem(key);
  } catch {
    // The current selection still works if browser storage is unavailable.
  }
}

type Tab = "chat" | "map" | "calendar";

const tabs: { id: Tab; label: string }[] = [
  { id: "chat", label: "채팅" },
  { id: "map", label: "학교 주변 지도" },
  { id: "calendar", label: "학과 일정" },
];

const tabIconFiles: Record<Tab, string> = {
  chat: "chat-ai.svg",
  map: "map.svg",
  calendar: "calendar.svg",
};

function TabIcon({ tab, selected, collapsed }: { tab: Tab; selected: boolean; collapsed: boolean }) {
  return (
    <span
      className={`shrink-0 bg-current mask-contain mask-center mask-no-repeat ${collapsed ? "opacity-100" : "opacity-55"} ${tab === "calendar" ? "size-[18px]" : "size-4"} ${selected ? brandIconColor : inactiveSidebarIconColor}`}
      style={{ maskImage: `url("${import.meta.env.BASE_URL}${tabIconFiles[tab]}")` }}
      aria-hidden="true"
    />
  );
}

function App() {
  const [restored] = useState(getCalendarReturn);
  const [googleStatus] = useState(() =>
    new URLSearchParams(window.location.search).get("google_calendar"),
  );
  const [activeTab, setActiveTab] = useState<Tab>(
    restored || googleStatus ? "calendar" : "chat",
  );
  const [calendarVisited, setCalendarVisited] = useState(
    activeTab === "calendar",
  );
  const [campus, setCampus] = useCampus();
  const [initialChat] = useState<ChatTab>(() => ({ id: crypto.randomUUID() }));
  const [chatTabs, setChatTabs] = useState([initialChat]);
  const [chatToDelete, setChatToDelete] = useState<ChatTab>();
  const [renamingId, setRenamingId] = useState<string>();
  const [renameValue, setRenameValue] = useState("");
  const [renameError, setRenameError] = useState("");
  const [deletingChat, setDeletingChat] = useState(false);
  const [deleteChatError, setDeleteChatError] = useState("");
  const [activeChatId, setActiveChatId] = useState(initialChat.id);
  const chatInteracted = useRef(false);
  const activeChat = chatTabs.find(({ id }) => id === activeChatId);
  const newChatSelected =
    activeTab === "chat" &&
    chatTabs.some(({ id, title }) => id === activeChatId && !title);
  const [mapMarkers, setMapMarkers] = useState<MapMarker[]>([]);
  // 장소마다 마지막으로 본 하트·좋아요 수. 채팅 답에 보관한 장소는 응답 당시 값이라
  // 장소 버튼으로 다시 열 때 이 값으로 덮는다 (지도에서 좋아요한 뒤 되돌아가지 않게).
  const knownLikes = useRef(
    new Map<string, Pick<MapMarker, "liked_by_me" | "like_count">>(),
  );
  // 지도 탭 채팅 팝업의 안쪽 자리. 선택된 대화의 ChatPanel을 여기에 그려
  // 채팅 탭과 지도 팝업이 같은 대화(같은 메시지·conversationId)를 쓰게 한다.
  const [mapChatSlot, setMapChatSlot] = useState<HTMLElement | null>(null);
  const mapHandle = useRef<MapHandle>(null);
  const getMapCenter = useCallback(() => mapHandle.current?.getCenter(), []);
  // 응답이 도착했을 때 선택된 대화인지 보려고 둔다 (이전 대화의 늦은 답은 마커를 안 바꿈).
  const activeChatRef = useRef(activeChatId);
  useEffect(() => {
    activeChatRef.current = activeChatId;
  }, [activeChatId]);
  const [placeToOpen, setPlaceToOpen] = useState<{ id: string }>();
  const [mapVisited, setMapVisited] = useState(false);
  const [session, setSession] = useState<Session>();
  const [dialog, setDialog] = useState<
    "login" | "onboarding" | "settings" | "logout"
  >();
  const [accountName, setAccountName] = useState<{
    id: number;
    name: string;
  }>();
  const [loggingOut, setLoggingOut] = useState(false);
  const [accountError, setAccountError] = useState("");
  const user = session?.user;
  const departmentId = user?.department_id;
  const userId = user?.id;
  const [historyErrorUser, setHistoryErrorUser] = useState<number>();
  const [historyAttempt, setHistoryAttempt] = useState(0);

  useEffect(() => {
    for (const { place_id, liked_by_me, like_count } of mapMarkers) {
      knownLikes.current.set(place_id, { liked_by_me, like_count });
    }
  }, [mapMarkers]);

  // liked_by_me는 사용자마다 다르므로 계정이 바뀌면 버린다.
  useEffect(() => {
    knownLikes.current.clear();
  }, [userId]);

  useEffect(() => {
    if (userId === undefined) return;
    const controller = new AbortController();
    getChatConversations(controller.signal)
      .then(({ items }) => {
        if (controller.signal.aborted) return;
        setHistoryErrorUser(undefined);
        if (!chatInteracted.current) {
          const lastId = readLastChat(userId);
          if (lastId && items.some(({ id }) => id === lastId)) {
            setActiveChatId(lastId);
          }
        }
        setChatTabs((current) => {
          const known = new Set(current.map(({ savedId }) => savedId));
          return [
            ...current,
            ...items
              .filter(({ id }) => !known.has(id))
              .map(({ id, title }) => ({
                id,
                title: title || "이전 대화",
                savedId: id,
                savedBy: userId,
                restoreId: id,
              })),
          ];
        });
      })
      .catch(() => {
        if (!controller.signal.aborted) setHistoryErrorUser(userId);
      });
    return () => controller.abort();
  }, [userId, historyAttempt]);

  useEffect(() => {
    if (
      userId !== undefined &&
      activeChat?.savedBy === userId &&
      activeChat.savedId
    ) {
      writeLastChat(userId, activeChat.savedId);
    }
  }, [userId, activeChat]);

  useEffect(() => {
    const controller = new AbortController();
    getSession(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setSession(data);
        if (data.user && data.needs_onboarding) setDialog("onboarding");
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setSession({ user: null, needs_onboarding: false });
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (departmentId == null) return;
    const controller = new AbortController();
    departments(controller.signal)
      .then(({ items }) => {
        const department = items.find(({ id }) => id === departmentId);
        if (department && !controller.signal.aborted)
          setAccountName(department);
      })
      .catch(() => {
        /* The session remains usable without the department name. */
      });
    return () => controller.abort();
  }, [departmentId]);

  // 대화가 바뀌면 지도 마커를 비운다. 이전 대화를 열어도 마커는 복원되지 않으므로
  // 다른 대화의 결과가 남아 있지 않게 한다 (결정 O2).
  const clearMapMarkers = useCallback(() => {
    setMapMarkers([]);
    setPlaceToOpen(undefined);
  }, []);

  const clearChats = useCallback(() => {
    clearMapMarkers();
    setChatToDelete(undefined);
    chatInteracted.current = false;
    const freshChat = { id: crypto.randomUUID() };
    setChatTabs([freshChat]);
    setActiveChatId(freshChat.id);
    setHistoryErrorUser(undefined);
  }, [clearMapMarkers]);

  const requireLogin = useCallback(() => {
    if (userId !== undefined) clearChats();
    setSession({ user: null, needs_onboarding: false });
    setDialog("login");
  }, [clearChats, userId]);

  async function signOut() {
    if (loggingOut) return;
    setLoggingOut(true);
    setAccountError("");
    try {
      await logout();
      setMapMarkers([]);
      setPlaceToOpen(undefined);
      clearChats();
      setSession({ user: null, needs_onboarding: false });
      setDialog(undefined);
      setActiveTab("chat");
    } catch (error) {
      setAccountError(
        error instanceof ApiError
          ? error.message
          : "로그아웃에 실패했습니다. 다시 시도해 주세요.",
      );
    } finally {
      setLoggingOut(false);
    }
  }

  /** stayOnMap: 지도 팝업의 "새 대화"처럼 지도 탭에 머문다. */
  function openChat(id: string, stayOnMap = false) {
    chatInteracted.current = true;
    const chat = chatTabs.find((item) => item.id === id);
    if (userId !== undefined && !chat?.title) {
      writeLastChat(userId);
    }
    if (id !== activeChatId) clearMapMarkers();
    setActiveChatId(id);
    if (!stayOnMap) setActiveTab("chat");
  }

  function startChat(stayOnMap = false) {
    clearMapMarkers();
    const emptyChat = chatTabs.find(({ title }) => !title);
    if (emptyChat) {
      openChat(emptyChat.id, stayOnMap);
      return;
    }
    const chat = { id: crypto.randomUUID() };
    setChatTabs((current) => [chat, ...current]);
    openChat(chat.id, stayOnMap);
  }

  async function commitRename(chat: ChatTab) {
  const title = renameValue.trim();
  setRenamingId(undefined);
  if (!title || title === chat.title || !chat.savedId) return;
  try {
    const saved = await renameChatConversation(chat.savedId, title);
    setChatTabs((current) =>
      current.map((item) =>
        item.id === chat.id ? { ...item, title: saved.title } : item,
      ),
    );
    setRenameError("");
  } catch (error) {
    setRenameError(
      error instanceof ApiError ? error.message : "제목을 바꾸지 못했어요.",
    );
  }
}

  async function confirmChatDeletion() {
    if (!chatToDelete || deletingChat) return;
    const { id, savedId, savedBy } = chatToDelete;
    setDeletingChat(true);
    setDeleteChatError("");
    try {
      if (savedId && savedBy !== undefined) {
        await deleteChatConversation(savedId).catch((error: unknown) => {
          if (!isConversationNotFound(error)) throw error;
        });
        if (readLastChat(savedBy) === savedId) writeLastChat(savedBy);
      }
      if (activeChatId === id) {
        clearMapMarkers();
        const next = chatTabs.find((chat) => chat.id !== id && !chat.title);
        const blank = next ?? { id: crypto.randomUUID() };
        setActiveChatId(blank.id);
        setChatTabs((current) => [
          ...current.filter((chat) => chat.id !== id),
          ...(!next ? [blank] : []),
        ]);
      } else {
        setChatTabs((current) => current.filter((chat) => chat.id !== id));
      }
      setChatToDelete(undefined);
    } catch (error) {
      setDeleteChatError(
        error instanceof ApiError ? error.message : "대화를 삭제하지 못했어요.",
      );
    } finally {
      setDeletingChat(false);
    }
  }

  useEffect(() => {
    if (restored) sessionStorage.removeItem(returnKey);
    if (googleStatus) {
      const url = new URL(window.location.href);
      url.searchParams.delete("google_calendar");
      window.history.replaceState(window.history.state, "", url);
    }
  }, [restored, googleStatus]);

  const googleNotice =
    googleStatus === "connected"
      ? "Google Calendar 연결이 완료되었습니다. 일정을 추가하려면 추가 버튼을 다시 눌러 주세요."
      : googleStatus === "denied"
        ? "Google 계정 연결이 취소되었습니다."
        : googleStatus === "account_mismatch"
          ? "기존에 연결한 Google 계정으로 다시 연결해 주세요."
          : googleStatus === "session_expired"
            ? "서비스 로그인이 만료되었습니다. 다시 로그인한 뒤 Google Calendar를 연결해 주세요."
            : googleStatus === "expired"
              ? "Google 연결 요청이 만료되었거나 유효하지 않습니다. 추가 버튼을 눌러 다시 연결해 주세요."
              : googleStatus
                ? "Google 계정을 연결하지 못했습니다."
                : restored
                  ? "일정 상세에서 다시 추가해 Google 계정 연결 상태를 확인해 주세요."
                  : "";
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [chatMenuOpen, setChatMenuOpen] = useState(true);

  return (
    <div className="flex min-h-screen flex-col bg-white pt-16 max-[600px]:pt-[58px]">
      <header className="fixed inset-x-0 top-0 z-30 flex h-16 items-center justify-between bg-white/90 px-[34px] shadow-[0_2px_8px_rgba(24,33,29,0.09)] backdrop-blur-sm max-[600px]:h-[58px] max-[600px]:px-[18px]">
        <a
          className="inline-flex items-center gap-[9px] text-[14px] font-[650] tracking-[0.035em] text-[#3a4541] no-underline"
          href="/"
          aria-label="SKKU MATE 홈"
        >
          <GraduationCap className={`size-[18px] shrink-0 ${brandIconColor}`} aria-hidden="true" />
          <span>SKKU MATE</span>
        </a>
        <div className="flex min-w-0 items-center gap-2.5">
          {user ? (
            <>
              <div className="grid min-w-0 gap-[3px] text-right text-[12px] [&>span]:truncate [&>strong]:truncate">
                <strong>{user.email}</strong>
                {departmentId == null ? (
                  <span>학과 미설정</span>
                ) : (
                  accountName?.id === departmentId && (
                    <span>{accountName.name}</span>
                  )
                )}
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="bg-transparent text-[#18212d] hover:bg-icon-hover hover:text-neutral-700"
                aria-label="계정 설정"
                disabled={loggingOut}
                onClick={() => setDialog("settings")}
              >
                <UserRoundCog className="size-5" aria-hidden="true" />
              </Button>
              <button
                className={loginButton}
                type="button"
                disabled={loggingOut}
                onClick={() => {
                  setAccountError("");
                  setDialog("logout");
                }}
              >
                Logout
              </button>
            </>
          ) : (
            <button
              className={loginButton}
              type="button"
              disabled={!session}
              onClick={() => setDialog("login")}
            >
              Login
            </button>
          )}
        </div>
      </header>

      <div className="flex min-h-[calc(100vh-64px)] flex-1 max-[600px]:min-h-[calc(100vh-58px)]">
        <aside
          className={`shrink-0 bg-[#376b5a] py-[18px] transition-[width,flex-basis] duration-[180ms] max-[600px]:w-[62px] max-[600px]:px-[7px] max-[600px]:py-3.5 ${isCollapsed ? "w-[68px] px-[9px]" : "w-[190px] px-3"}`}
          aria-label="주 메뉴"
        >
          <button
            className={`mb-3 flex h-9 w-full cursor-pointer items-center rounded-[5px] border-0 bg-transparent text-[18px] font-semibold ${inactiveSidebarIconColor} hover:bg-white/12 max-[600px]:justify-center max-[600px]:px-0 ${isCollapsed ? "justify-center px-0" : "justify-end px-3"}`}
            type="button"
            aria-label={isCollapsed ? "메뉴 펼치기" : "메뉴 접기"}
            aria-expanded={!isCollapsed}
            onClick={() => setIsCollapsed((collapsed) => !collapsed)}
          >
            <span aria-hidden="true">{isCollapsed ? "»" : "«"}</span>
          </button>

          <nav className="flex flex-col gap-[7px]">
            {tabs.map((tab) => {
              const hasChatMenu = tab.id === "chat" && !isCollapsed;
              return (
                <Fragment key={tab.id}>
                  <div className="relative">
                    <button
                      className={`flex min-h-[42px] w-full cursor-pointer items-center gap-3 overflow-hidden rounded-md border-0 text-left text-[14px] font-semibold whitespace-nowrap transition-colors duration-[140ms] max-[600px]:justify-center max-[600px]:px-0 ${isCollapsed ? "justify-center px-0" : "px-3"} ${hasChatMenu ? "pr-9 max-[600px]:pr-5" : ""} ${activeTab === tab.id ? "bg-white text-[#34443e] shadow-[0_2px_6px_rgba(22,56,44,0.12)]" : "bg-transparent text-white hover:bg-white/16"}`}
                      type="button"
                      aria-label={tab.label}
                      aria-current={activeTab === tab.id ? "page" : undefined}
                      title={isCollapsed ? tab.label : undefined}
                      onClick={() => {
                        setActiveTab(tab.id);
                        if (tab.id === "calendar") setCalendarVisited(true);
                        if (tab.id === "map") setMapVisited(true);
                      }}
                    >
                      <TabIcon tab={tab.id} selected={activeTab === tab.id} collapsed={isCollapsed} />
                      <span
                        className={
                          isCollapsed ? "hidden" : "truncate max-[600px]:hidden"
                        }
                      >
                        {tab.label}
                      </span>
                    </button>
                    {hasChatMenu && (
                      <button
                        type="button"
                        aria-label={
                          chatMenuOpen ? "채팅 목록 접기" : "채팅 목록 펼치기"
                        }
                        aria-expanded={chatMenuOpen}
                        aria-controls="chat-sidebar-items"
                        onClick={() => setChatMenuOpen((open) => !open)}
                        className={`absolute top-1/2 right-1 flex h-8 w-7 -translate-y-1/2 cursor-pointer items-center justify-center rounded-md border-0 bg-transparent max-[600px]:right-0 max-[600px]:w-5 ${activeTab === "chat" ? brandIconColor : inactiveSidebarIconColor} ${activeTab === "chat" ? "hover:bg-black/8" : "hover:bg-white/16"}`}
                      >
                        <ChevronDown
                          className={`size-3.5 opacity-55 transition-transform ${chatMenuOpen ? "" : "-rotate-90"}`}
                          aria-hidden="true"
                        />
                      </button>
                    )}
                  </div>
                  {hasChatMenu && (
                    <div
                      id="chat-sidebar-items"
                      hidden={!chatMenuOpen}
                      className={chatMenuOpen ? "grid gap-[7px]" : undefined}
                    >
                      <button
                        type="button"
                        onClick={() => startChat()}
                        aria-label="새 대화"
                        aria-current={newChatSelected ? "true" : undefined}
                        title="새 대화"
                        className="ml-3 flex min-h-9 cursor-pointer items-center gap-2 rounded-md border-0 bg-transparent px-3 text-left text-[13px] font-semibold text-white hover:bg-white/16 aria-current:bg-white aria-current:text-[#453d36] max-[600px]:ml-0 max-[600px]:justify-center max-[600px]:px-0"
                      >
                        <Plus className={`size-3.5 shrink-0 opacity-55 ${newChatSelected ? brandIconColor : inactiveSidebarIconColor}`} aria-hidden="true" />
                        <span className="max-[600px]:hidden">새 대화</span>
                      </button>
                      {userId !== undefined && historyErrorUser === userId && (
                        <button
                          type="button"
                          className="ml-3 cursor-pointer rounded-md border-0 bg-white/15 p-2 text-xs text-white"
                          onClick={() =>
                            setHistoryAttempt((attempt) => attempt + 1)
                          }
                        >
                          대화 목록 다시 불러오기
                        </button>
                      )}
                      {chatTabs.some(({ title }) => title) && (
                        <>
                        <ul
                          aria-label="열린 대화"
                          className="m-0 ml-3 max-h-[40dvh] list-none space-y-1 overflow-y-auto p-0 max-[600px]:ml-0"
                        >
                          {chatTabs
                            .filter(({ title }) => title)
                            .map((chat) => {
                              const { id, title, sending } = chat;
                              const selected =
                                activeTab === "chat" && activeChatId === id;
                              return (
                                <li key={id} className="group relative">
                                  {renamingId === id ? (
                                    <input
                                      autoFocus
                                      value={renameValue}
                                      maxLength={100}
                                      aria-label="대화 제목"
                                      onChange={(e) => setRenameValue(e.target.value)}
                                      onBlur={() => commitRename(chat)}
                                      onKeyDown={(e) => {
                                        if (e.key === "Enter") e.currentTarget.blur();
                                        if (e.key === "Escape") setRenamingId(undefined);
                                      }}
                                      className="min-h-9 w-full rounded-md border-0 bg-white px-3 text-[13px] text-[#453d36]"
                                    />
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => openChat(id)}
                                      aria-label={title}
                                      aria-current={selected ? "true" : undefined}
                                      title={title}
                                      className={`flex min-h-9 w-full cursor-pointer items-center gap-2 rounded-md border-0 pr-16 pl-3 text-left text-[13px] font-medium max-[600px]:justify-start max-[600px]:px-1.5 ${selected ? "bg-white text-[#453d36]" : "bg-transparent text-white hover:bg-white/16"}`}
                                    >
                                      <MessageSquare
                                        className={`size-3.5 shrink-0 opacity-55 ${selected ? brandIconColor : inactiveSidebarIconColor}`}
                                        strokeWidth={2.25}
                                        aria-hidden="true"
                                      />
                                      <span className="truncate max-[600px]:hidden">{title}</span>
                                    </button>
                                  )}
                                  {chat.savedBy !== undefined && renamingId !== id && (
                                    <button
                                      type="button"
                                      aria-label={`${title} 제목 수정`}
                                      disabled={sending}
                                      onClick={() => {
                                        setRenameError("");
                                        setRenameValue(title ?? "");
                                        setRenamingId(id);
                                      }}
                                      className={`pointer-events-none absolute top-1/2 right-8 grid size-7 -translate-y-1/2 cursor-pointer place-items-center rounded-md border-0 bg-transparent opacity-0 transition-opacity hover:bg-black/10 focus-visible:pointer-events-auto focus-visible:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 group-focus-within:pointer-events-auto group-focus-within:opacity-100 disabled:invisible [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100 max-[600px]:hidden ${selected ? brandIconColor : inactiveSidebarIconColor}`}
                                    >
                                      <Pencil className="size-4" aria-hidden="true" />
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    aria-label={`${title} 대화 삭제`}
                                    disabled={sending}
                                    onClick={() => {
                                      setDeleteChatError("");
                                      setChatToDelete(chat);
                                    }}
                                    className={`pointer-events-none absolute top-1/2 right-1 grid size-7 -translate-y-1/2 cursor-pointer place-items-center rounded-md border-0 bg-transparent opacity-0 transition-opacity hover:bg-black/10 focus-visible:pointer-events-auto focus-visible:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 group-focus-within:pointer-events-auto group-focus-within:opacity-100 disabled:invisible [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100 max-[600px]:right-0 max-[600px]:w-5 ${selected ? brandIconColor : inactiveSidebarIconColor}`}
                                  >
                                    <Trash2 className="size-4" aria-hidden="true" />
                                  </button>
                                </li>
                              );
                            })}
                        </ul>
                        {renameError && (
                          <p className="ml-3 text-xs text-white/80" role="alert">
                            {renameError}
                          </p>
                        )}
                        </>
                      )}
                    </div>
                  )}
                </Fragment>
              );
            })}
          </nav>
        </aside>

        <main
          className="min-w-0 flex-1 bg-white"
          aria-label={`${tabs.find((tab) => tab.id === activeTab)?.label} 화면`}
        >
          {chatTabs.map(({ id, restoreId }) => {
            const inChatTab = activeTab === "chat" && activeChatId === id;
            // 지도 탭에서는 선택된 대화를 팝업 자리에 그린다 (같은 컴포넌트라 같은 대화).
            const inMapPopup =
              activeTab === "map" && activeChatId === id && mapChatSlot !== null;
            return (
              <div key={id} hidden={!inChatTab}>
                <ChatPanel
                  campus={campus}
                  onCampusChange={setCampus}
                  visible={inChatTab || inMapPopup}
                  savedConversationId={restoreId}
                  mapSlot={inMapPopup ? mapChatSlot : undefined}
                  getLocation={getMapCenter}
                  onSendingChange={(sending) => {
                    setChatTabs((current) =>
                      current.map((chat) =>
                        chat.id === id ? { ...chat, sending } : chat,
                      ),
                    );
                  }}
                  onConversationSaved={(savedId) => {
                    setChatTabs((current) => {
                      const chat = current.find((item) => item.id === id);
                      if (!chat) return current;
                      return [
                        { ...chat, savedId, savedBy: userId },
                        ...current.filter(
                          (item) => item.id !== id && item.savedId !== savedId,
                        ),
                      ];
                    });
                  }}
                  onFirstMessage={(text) => {
                    chatInteracted.current = true;
                    const title = text.replace(/\s+/g, " ");
                    setChatTabs((current) =>
                      current.map((chat) =>
                        chat.id === id ? { ...chat, title } : chat,
                      ),
                    );
                  }}
                  onMapArtifacts={(artifacts, sentCampus) => {
                    // 답을 기다리는 사이 다른 대화로 옮겼으면 그 답은 마커에 넣지 않는다
                    // (메시지에는 남음). 그 밖에는 어느 탭에서 받은 응답이든 같은 규칙
                    // (장소 교체, 빈 결과면 모두 지움, map artifact가 없으면 그대로).
                    if (activeChatRef.current !== id) return;
                    setMapMarkers((prev) =>
                      applyMapArtifacts(prev, artifacts, sentCampus),
                    );
                  }}
                  onOpenPlace={(place, results) => {
                    setCampus(place.campus);
                    setMapMarkers(
                      results.map((result) => {
                        const known = knownLikes.current.get(result.place_id);
                        return known ? { ...result, ...known } : result;
                      }),
                    );
                    setPlaceToOpen({ id: place.place_id });
                    setMapVisited(true);
                    setActiveTab("map");
                  }}
                />
              </div>
            );
          })}
          {calendarVisited && (
            <div hidden={activeTab !== "calendar"}>
              <CalendarLayout>
                {!session && !calendarPreview && !restored ? (
                  <LoadingIndicator
                    label="로그인 상태를 확인하는 중"
                    className="absolute inset-0"
                  />
                ) : (
                  <Suspense
                    fallback={
                      <LoadingIndicator
                        label="달력을 불러오는 중"
                        className="absolute inset-0"
                      />
                    }
                  >
                    <CalendarPage
                      defaultId={
                        calendarPreview
                          ? softwareDepartment.departmentId
                          : (user?.department_id ?? null)
                      }
                      visible={activeTab === "calendar"}
                      restored={restored}
                      googleNotice={googleNotice}
                      onLogin={requireLogin}
                    />
                  </Suspense>
                )}
              </CalendarLayout>
            </div>
          )}
          {mapVisited && (
            <div hidden={activeTab !== "map"}>
              <Suspense
                fallback={
                  <LoadingIndicator
                    label="지도를 불러오는 중"
                    className={pageLoading}
                  />
                }
              >
                <MapDevHarness
                  visible={activeTab === "map"}
                  campus={campus}
                  onCampusChange={setCampus}
                  userId={user?.id ?? null}
                  onRequireLogin={requireLogin}
                  mapMarkers={mapMarkers}
                  onMapMarkersChange={setMapMarkers}
                  placeToOpen={placeToOpen}
                  mapRef={mapHandle}
                  onChatSlotChange={setMapChatSlot}
                  onNewChat={() => startChat(true)}
                />
              </Suspense>
            </div>
          )}
        </main>
      </div>
      {chatToDelete && (
        <AppModal
          title="이 대화를 삭제할까요?"
          headerIcon={
            <Trash2
              className="mb-2 size-9 text-destructive"
              strokeWidth={1.75}
              aria-hidden="true"
            />
          }
          description={
            chatToDelete.savedBy !== undefined
              ? "저장된 메시지도 함께 삭제되며 되돌릴 수 없어요."
              : "이 대화를 현재 목록에서 지워요."
          }
          className={confirmationModal}
          showCloseButton={false}
          onClose={() => {
            if (!deletingChat) setChatToDelete(undefined);
          }}
        >
          {deleteChatError && (
            <p role="alert" className="m-0 text-sm text-destructive">
              {deleteChatError}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              className={cancelButton}
              disabled={deletingChat}
              onClick={() => setChatToDelete(undefined)}
            >
              취소
            </Button>
            <Button
              type="button"
              variant="ghost"
              className="bg-transparent font-semibold text-destructive hover:bg-destructive/10 hover:text-destructive"
              disabled={deletingChat}
              onClick={() => void confirmChatDeletion()}
            >
              {deletingChat ? "삭제 중…" : "삭제"}
            </Button>
          </div>
        </AppModal>
      )}
      {dialog === "logout" && user && (
        <AppModal
          title="로그아웃하시겠어요?"
          headerIcon={
            <Info
              className="mb-2 size-9 text-primary"
              strokeWidth={1.75}
              aria-hidden="true"
            />
          }
          description="로그아웃하면 다음 로그인 시 교내 이메일 인증이 필요해요."
          className={confirmationModal}
          showCloseButton={false}
          onClose={() => {
            if (!loggingOut) setDialog(undefined);
          }}
        >
          {accountError && (
            <p className="m-0 text-sm text-destructive" role="alert">
              {accountError}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              disabled={loggingOut}
              className={cancelButton}
              onClick={() => setDialog(undefined)}
            >
              취소
            </Button>
            <Button
              type="button"
              variant="ghost"
              disabled={loggingOut}
              className="bg-transparent font-semibold text-primary hover:bg-icon-hover hover:text-primary"
              onClick={() => void signOut()}
            >
              {loggingOut ? "로그아웃 중…" : "로그아웃"}
            </Button>
          </div>
        </AppModal>
      )}
      {dialog === "login" && (
        <LoginDialog
          onClose={() => setDialog(undefined)}
          onVerified={(data) => {
            setSession(data);
            setDialog(data.needs_onboarding ? "onboarding" : undefined);
          }}
        />
      )}
      {(dialog === "settings" || dialog === "onboarding") && user && (
        <ProfileDialog
          mode={dialog}
          onClose={() => setDialog(undefined)}
          onUnauthorized={requireLogin}
          onSaved={(user) => {
            setSession({ user, needs_onboarding: false });
            setDialog(undefined);
          }}
        />
      )}
    </div>
  );
}

export default App;
