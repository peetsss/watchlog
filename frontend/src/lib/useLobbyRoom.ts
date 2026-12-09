import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type LobbyView, lobbyToView } from "./adapters";
import { ApiError } from "./api";
import {
  type LobbyAction,
  type LobbyActionPayload,
  leaveLobby,
  performLobbyAction,
  useLobbyState,
} from "./api-lobby";
import {
  type LobbyCloseReason,
  type LobbyConnection,
  LobbySocket,
  type LobbySocketEvent,
} from "./lobby-socket";
import { lobbyKeys } from "./query-keys";
import { invalidateNightChanged, invalidateNightLeft, invalidateSession } from "./query-policy";

const REST_FALLBACK_INTERVAL_MS = 5_000;

function actionError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "The room couldn't complete that action.";
}

export function useLobbyRoom(lobbyId: string | undefined) {
  const queryClient = useQueryClient();
  const stateQuery = useLobbyState(lobbyId);
  const socketRef = useRef<LobbySocket | null>(null);
  const fallbackInFlightRef = useRef(false);
  const [connection, setConnection] = useState<LobbyConnection>("connecting");
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [closed, setClosed] = useState<LobbyCloseReason | null>(null);
  const [restartedTo, setRestartedTo] = useState<string | null>(null);

  const cacheKey = useMemo(() => lobbyKeys.state(lobbyId ?? ""), [lobbyId]);

  const applyState = useCallback(
    (next: LobbyView) => {
      if (!lobbyId) return;
      const previous = queryClient.getQueryData<LobbyView>(cacheKey);
      if (previous && next.version < previous.version) return;

      queryClient.setQueryData(cacheKey, next);
      invalidateNightChanged(queryClient, previous, next);
    },
    [cacheKey, lobbyId, queryClient],
  );

  useEffect(() => {
    if (!lobbyId) return;
    setClosed(null);
    setRestartedTo(null);
    setActionMessage(null);
    setConnection("connecting");

    const socket = new LobbySocket(lobbyId, (event: LobbySocketEvent) => {
      if (event.type === "connection") {
        setConnection(event.state);
        if (event.state === "offline") setPendingAction(null);
        return;
      }
      if (event.type === "state") {
        applyState(lobbyToView(event.lobby));
        setPendingAction(null);
        setActionMessage(null);
        return;
      }
      if (event.type === "error") {
        setPendingAction(null);
        setActionMessage(event.message);
        return;
      }
      if (event.type === "removed") {
        setPendingAction(null);
        setClosed("removed");
        return;
      }
      if (event.type === "left") {
        setClosed("left");
        return;
      }
      if (event.type === "restarted") {
        setRestartedTo(event.newLobbyId);
        return;
      }
      setPendingAction(null);
      setClosed((value) => value ?? event.reason);
      if (event.reason === "unauthorized") invalidateSession(queryClient);
    });
    socketRef.current = socket;
    socket.connect();

    return () => {
      socketRef.current = null;
      socket.close();
    };
  }, [applyState, lobbyId, queryClient]);

  useEffect(() => {
    if (!lobbyId || closed || connection === "open") return;
    const timer = window.setInterval(() => {
      if (fallbackInFlightRef.current) return;
      fallbackInFlightRef.current = true;
      void stateQuery.refetch().finally(() => {
        fallbackInFlightRef.current = false;
      });
    }, REST_FALLBACK_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [closed, connection, lobbyId, stateQuery.refetch]);

  useEffect(() => {
    if (connection === "open" || !(stateQuery.error instanceof ApiError)) return;
    if (stateQuery.error.status === 401) {
      setClosed((value) => value ?? "unauthorized");
    } else if (stateQuery.error.status === 403) {
      setClosed((value) => value ?? "forbidden");
    } else if (stateQuery.error.status === 404) {
      setClosed((value) => value ?? "not_found");
    }
  }, [connection, stateQuery.error]);

  const send = useCallback(
    async (action: LobbyAction, payload: LobbyActionPayload = {}): Promise<boolean> => {
      if (!lobbyId) return false;
      setActionMessage(null);
      setPendingAction(action);

      const socket = socketRef.current;
      if (socket?.isOpen) {
        if (socket.send(action, payload)) return true;
        setActionMessage("The room connection dropped. Try again.");
        setPendingAction(null);
        return false;
      }

      try {
        const next = await performLobbyAction(lobbyId, action, payload);
        if (next) applyState(next);
        return true;
      } catch (error) {
        setActionMessage(actionError(error));
        return false;
      } finally {
        setPendingAction(null);
      }
    },
    [applyState, lobbyId],
  );

  const leave = useCallback(async (): Promise<boolean> => {
    if (!lobbyId) return false;
    setPendingAction("leave");
    setActionMessage(null);
    try {
      await leaveLobby(lobbyId);
      setClosed("left");
      invalidateNightLeft(queryClient);
      return true;
    } catch (error) {
      setActionMessage(actionError(error));
      return false;
    } finally {
      setPendingAction(null);
    }
  }, [lobbyId, queryClient]);

  const end = useCallback(async (): Promise<boolean> => {
    if (!lobbyId) return false;
    setPendingAction("end");
    setActionMessage(null);
    try {
      const next = await performLobbyAction(lobbyId, "end");
      if (next) applyState(next);
      return true;
    } catch (error) {
      setActionMessage(actionError(error));
      return false;
    } finally {
      setPendingAction(null);
    }
  }, [applyState, lobbyId]);

  const restart = useCallback(async (): Promise<string | null> => {
    if (!lobbyId) return null;
    setPendingAction("restart");
    setActionMessage(null);
    try {
      const next = await performLobbyAction(lobbyId, "restart");
      if (next) {
        queryClient.setQueryData(lobbyKeys.state(next.uuid), next);
        setRestartedTo(next.uuid);
      }
      return next?.uuid ?? null;
    } catch (error) {
      setActionMessage(actionError(error));
      return null;
    } finally {
      setPendingAction(null);
    }
  }, [lobbyId, queryClient]);

  return {
    lobby: stateQuery.data ?? null,
    isPending: stateQuery.isPending,
    error: stateQuery.error,
    refetch: stateQuery.refetch,
    connection,
    pendingAction,
    actionMessage,
    closed,
    restartedTo,
    send,
    leave,
    end,
    restart,
  };
}
