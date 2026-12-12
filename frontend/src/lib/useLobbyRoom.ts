import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type LobbyView, lobbyToView } from "./adapters";
import { ApiError } from "./api";
import {
  type LobbyAction,
  type LobbyActionPayload,
  type LobbyIdeaInput,
  leaveLobby,
  performLobbyAction,
  replaceLobbyIdeas,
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

  const cacheKey = useMemo(() => lobbyKeys.state(lobbyId), [lobbyId]);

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

  const beginAction = useCallback((action: string) => {
    setActionMessage(null);
    setPendingAction(action);
  }, []);

  const failAction = useCallback((message: string) => {
    setActionMessage(message);
    setPendingAction(null);
  }, []);

  const run = useCallback(
    async <T>(action: string, task: () => Promise<T>): Promise<T | undefined> => {
      beginAction(action);
      try {
        return await task();
      } catch (error) {
        setActionMessage(actionError(error));
        return undefined;
      } finally {
        setPendingAction(null);
      }
    },
    [beginAction],
  );

  const send = useCallback(
    async (action: LobbyAction, payload: LobbyActionPayload = {}): Promise<boolean> => {
      if (!lobbyId) return false;

      const socket = socketRef.current;
      if (socket?.isOpen) {
        beginAction(action);
        if (socket.send(action, payload)) return true;
        failAction("The room connection dropped. Try again.");
        return false;
      }

      const done = await run(action, async () => {
        const next = await performLobbyAction(lobbyId, action, payload);
        if (next) applyState(next);
        return true;
      });
      return done ?? false;
    },
    [applyState, beginAction, failAction, lobbyId, run],
  );

  const updateIdeas = useCallback(
    async (ideas: LobbyIdeaInput[]): Promise<string | null> => {
      if (!lobbyId) return "The room is not ready.";
      beginAction("ideas");
      try {
        const next = await replaceLobbyIdeas(lobbyId, ideas);
        applyState(next);
        return null;
      } catch (error) {
        return actionError(error);
      } finally {
        setPendingAction(null);
      }
    },
    [applyState, beginAction, lobbyId],
  );

  const leave = useCallback(async (): Promise<boolean> => {
    if (!lobbyId) return false;
    const done = await run("leave", async () => {
      await leaveLobby(lobbyId);
      return true;
    });
    if (!done) return false;
    setClosed("left");
    invalidateNightLeft(queryClient);
    return true;
  }, [lobbyId, queryClient, run]);

  const end = useCallback(async (): Promise<boolean> => {
    if (!lobbyId) return false;
    const next = await run("end", () => performLobbyAction(lobbyId, "end"));
    if (next === undefined) return false;
    if (next) applyState(next);
    return true;
  }, [applyState, lobbyId, run]);

  const restart = useCallback(async (): Promise<string | null> => {
    if (!lobbyId) return null;
    const next = await run("restart", () => performLobbyAction(lobbyId, "restart"));
    if (next === undefined) return null;
    if (next) {
      queryClient.setQueryData(lobbyKeys.state(next.uuid), next);
      setRestartedTo(next.uuid);
    }
    return next?.uuid ?? null;
  }, [lobbyId, queryClient, run]);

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
    updateIdeas,
    leave,
    end,
    restart,
  };
}
