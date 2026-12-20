"use client";

import {useEffect, useRef, useState} from "react";
import {api} from "./api";
import {friendlyError, type PracticeDraft, type PracticeResult} from "./learning";

type RecoveryDraft = {value: string; revision: number; operation?: string};

function readRecovery(key: string): RecoveryDraft | undefined {
  try {
    const entry = JSON.parse(localStorage.getItem(key) ?? "null");
    if (typeof entry?.value === "string" && Number.isSafeInteger(entry.revision)) return entry;
  } catch {
    return undefined;
  }
}

export function olderLocalDrafts(slug: string, node: string, workspace: string | null, version: string) {
  const prefix = workspace ? ["lore-practice", workspace, slug, node] : ["lore-practice", slug, node];
  const drafts: {version: string; question: string; value: string}[] = [];
  try {
    const start = JSON.stringify(prefix).slice(0, -1) + ",";
    for (const key of Object.keys(localStorage)) {
      if (!key.startsWith(start)) continue;
      const identity = JSON.parse(key);
      if (!Array.isArray(identity) || identity.length !== prefix.length + 2) continue;
      const [previous, question] = identity.slice(prefix.length);
      if (typeof previous !== "string" || typeof question !== "string" || previous === version) continue;
      const draft = readRecovery(key);
      if (draft?.value.trim()) drafts.push({version: previous, question, value: draft.value});
    }
  } catch {
    // SQLite history remains accessible when local storage is unavailable.
  }
  return drafts;
}

function writeRecovery(key: string, value: RecoveryDraft | null) {
  try {
    if (value) localStorage.setItem(key, JSON.stringify(value));
    else localStorage.removeItem(key);
  } catch {
    // SQLite autosave is still available when browser storage is full or disabled.
  }
}

export function usePracticeDraft({
  slug, nodeId, workspace, version, question, remoteDraft, remoteResult, outdated,
}: {
  slug: string; nodeId: string; workspace: string | null; version: string; question: string;
  remoteDraft: PracticeDraft; remoteResult?: PracticeResult; outdated: boolean;
}) {
  const legacyKey = JSON.stringify(["lore-practice", slug, nodeId, version, question]);
  const recoveryKey = workspace ? JSON.stringify(["lore-practice", workspace, slug, nodeId, version, question]) : legacyKey;
  const [recovery] = useState(() => readRecovery(recoveryKey));
  const [draft, setDraft] = useState(remoteDraft);
  const recovered = recovery?.operation && recovery.operation === remoteResult?.operation ? undefined : recovery;
  const [value, setValue] = useState(recovered?.value ?? remoteDraft.value);
  const currentValue = useRef(value);
  const [writingDraft, setWritingDraft] = useState(false);
  const [result, setResult] = useState(remoteResult);
  const awaitingResult = useRef<number | null>(null);
  const [dirty, setDirty] = useState(!!recovered && recovered.value !== remoteDraft.value);
  const [conflict, setConflict] = useState<PracticeDraft | undefined>(() =>
    recovered && recovered.value !== remoteDraft.value && recovered.revision !== remoteDraft.revision ? remoteDraft : undefined);
  const saving = useRef(false);
  const flushRef = useRef<(() => void) | null>(null);
  const [busy, setBusy] = useState(false);
  const [pendingLock, setPendingLock] = useState<string>();
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const operation = useRef<string | null>(recovered?.operation ?? null);
  useEffect(() => {
    if (!pendingLock) return;
    if (conflict || outdated) {
      setPendingLock(undefined);
      return;
    }
    if (busy || saving.current || remoteDraft.revision > draft.revision) return;
    setPendingLock(undefined);
    void save(false, draft, pendingLock);
  });
  useEffect(() => {
    if (recovery?.operation && recovery.operation === remoteResult?.operation &&
        readRecovery(recoveryKey)?.operation === recovery.operation) writeRecovery(recoveryKey, null);
  }, [recovery, recoveryKey, remoteResult?.operation]);
  useEffect(() => {
    if (busy || remoteDraft.revision <= draft.revision) return;
    const confirmed = !!operation.current && operation.current === remoteResult?.operation;
    if (dirty && value !== remoteDraft.value && !confirmed) setConflict(remoteDraft);
    else {
      if (confirmed) {
        if (readRecovery(recoveryKey)?.operation === operation.current) writeRecovery(recoveryKey, null);
        operation.current = null;
        setStatus("作答已保存到本机");
        setError("");
      }
      setDraft(remoteDraft);
      currentValue.current = remoteDraft.value;
      setValue(remoteDraft.value);
      setResult(remoteResult);
      setDirty(false);
      setConflict(undefined);
      if (readRecovery(recoveryKey)?.value === remoteDraft.value) writeRecovery(recoveryKey, null);
    }
  }, [remoteDraft, remoteResult, draft.revision, dirty, value, recoveryKey, busy]);
  useEffect(() => {
    // A write conflict can arrive before the practice-state refresh with its grading result.
    if (awaitingResult.current === remoteDraft.revision && draft.revision === remoteDraft.revision) {
      awaitingResult.current = null;
      setResult(remoteResult);
      return;
    }
    if (remoteResult && remoteResult.operation === result?.operation && remoteResult.feedback && !result.feedback) {
      setResult(remoteResult);
      setError("");
    }
  }, [remoteResult, result, remoteDraft.revision, draft.revision]);
  function change(text: string) {
    currentValue.current = text;
    writeRecovery(recoveryKey, text === draft.value && !saving.current ? null : {value: text, revision: draft.revision});
    setValue(text);
    setDirty(text !== draft.value);
    setError("");
    setStatus("");
    operation.current = null;
  }

  async function save(submit: boolean, baseline = draft, nextValue = value, assisted = false) {
    if (saving.current || busy || outdated || (!submit && operation.current)) return;
    saving.current = true;
    setWritingDraft(!submit && nextValue === value);
    setBusy(true);
    setError("");
    let written = readRecovery(recoveryKey);
    try {
      const payload = {question: question, version, expected_revision: baseline.revision, value: nextValue};
      let saved: PracticeDraft;
      if (submit) {
        operation.current ??= crypto.randomUUID();
        written = {value: nextValue, revision: baseline.revision, operation: operation.current};
        writeRecovery(recoveryKey, written);
        const response = await api.submitPractice(slug, nodeId, {...payload, operation: operation.current, ...(assisted && {assisted})});
        if (response.conflict) {
          operation.current = null;
          writeRecovery(recoveryKey, {value: nextValue, revision: baseline.revision});
          setConflict(response.draft);
          return;
        }
        setResult(response.result);
        saved = response.draft;
        currentValue.current = saved.value;
        setValue(saved.value);
        setStatus("作答已保存到本机");
        operation.current = null;
      } else {
        const response = await api.savePracticeDraft(slug, nodeId, payload);
        if (response.conflict && response.value !== nextValue) {
          setConflict(response);
          return;
        }
        saved = response;
        if (nextValue !== value) {
          currentValue.current = saved.value;
          setValue(saved.value);
        }
        setStatus(nextValue === value ? "草稿已保存到本机" : "预测已锁定，接下来记录实测结果。");
      }
      setDraft(saved);
      const latest = readRecovery(recoveryKey);
      const next = currentValue.current;
      if ((latest?.value === next || latest?.value === written?.value) &&
          latest?.revision === written?.revision && latest?.operation === written?.operation) {
        writeRecovery(recoveryKey, next === saved.value ? null : {value: next, revision: saved.revision});
      }
      setConflict(undefined);
      setDirty(next !== saved.value);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      saving.current = false;
      setWritingDraft(false);
      setBusy(false);
    }
  }

  useEffect(() => {
    flushRef.current = dirty && !conflict && !outdated && !busy ? () => { void save(false); } : null;
  });
  useEffect(() => {
    if (!dirty || conflict || outdated || busy || error) return;
    const timer = window.setTimeout(() => flushRef.current?.(), 400);
    return () => window.clearTimeout(timer);
  }, [value, dirty, conflict, outdated, busy, error]);
  useEffect(() => {
    const applied = () => {flushRef.current = null;};
    window.addEventListener("lore-sync-applied", applied);
    return () => {
      window.removeEventListener("lore-sync-applied", applied);
      flushRef.current?.();
    };
  }, []);
  function adoptRemote() {
    if (!conflict) return;
    currentValue.current = conflict.value;
    writeRecovery(recoveryKey, null);
    setDraft(conflict);
    setValue(conflict.value);
    awaitingResult.current = conflict.revision;
    setResult(undefined);
    setStatus("");
    setError("");
    setConflict(undefined);
    setDirty(false);
    operation.current = null;
  }

  function overwriteRemote() {
    if (!conflict) return;
    operation.current = null;
    void save(false, conflict);
  }

  return {value, draft, result, conflict, dirty, writingDraft, busy, status, error, saving,
    awaitingSubmission: !!operation.current,
    change, save, pendingLock: pendingLock !== undefined, lockPrediction: setPendingLock,
    adoptRemote, overwriteRemote, setBusy, setError, setResult};
}
