import { useEffect, useRef, useState } from "react";

export const MEMORY_KEY = "crtrainer.workbench.form.v1";

const text = (value, fallback = "") => (typeof value === "string" ? value : fallback);
const choice = (value, options) => (options.includes(value) ? value : options[0]);
const numberInput = (value, fallback) =>
  Number.isFinite(value) || (typeof value === "string" && /^\d*$/.test(value)) ? value : fallback;

// The same explicit allowlist applies to reads and writes, including nested task data.
// Never persist request bodies, credentials, device state or preflight results.
export function formValues(value) {
  const data = value ?? {};
  const params = data.trainParams ?? {};
  const remote = data.remote ?? {};
  const policy = choice(data.policy, ["ACT", "π0.5"]);
  return {
    datasetName: text(data.datasetName),
    collectionParent: text(data.collectionParent),
    task: text(data.task),
    source: text(data.source),
    destination: text(data.destination),
    convertPrompt: text(data.convertPrompt),
    taskMode: choice(data.taskMode, ["single", "cosmetics"]),
    rate: numberInput(data.rate, "30"),
    policy,
    trainMode: policy === "π0.5" ? "remote" : choice(data.trainMode, ["local", "remote"]),
    trainDataset: text(data.trainDataset),
    output: text(data.output),
    job: text(data.job),
    trainParams: {
      batch: numberInput(params.batch, 16),
      steps: numberInput(params.steps, 30000),
      workers: numberInput(params.workers, 16),
      chunk: numberInput(params.chunk, 50),
      save: numberInput(params.save, 5000),
      log: numberInput(params.log, 200),
    },
    remote: {
      host: text(remote.host),
      user: text(remote.user, "dobot"),
      port: numberInput(remote.port, 22),
      python: text(remote.python),
      root: text(remote.root),
      path: text(remote.path),
    },
    remoteOutput: text(data.remoteOutput),
    remotePretrained: text(data.remotePretrained),
    checkpoint: text(data.checkpoint),
    inferPolicy: choice(data.inferPolicy, ["ACT", "π0.5"]),
    inferMode: choice(data.inferMode, ["fixed", "segmented_cosmetics"]),
    inferPrompt: text(data.inferPrompt),
    device: choice(data.device, ["cuda", "cpu"]),
    initialPose: data.initialPose !== false,
    autoStateCenter: data.autoStateCenter === true,
    // Auto-linked poses must be resolved again against the current checkpoint.
    stateCenter: data.autoStateCenter === true ? "" : text(data.stateCenter),
    replayPath: text(data.replayPath),
  };
}

export function readMemory(storage) {
  const raw = storage.getItem(MEMORY_KEY);
  try {
    return formValues(JSON.parse(raw));
  } catch {
    return formValues();
  }
}

export function saveChanges(storage, previous, current) {
  // Merge only edited fields so an idle tab cannot repopulate a cleared form.
  const saved = readMemory(storage);
  for (const key of Object.keys(saved)) {
    if (previous[key] !== current[key]) saved[key] = current[key];
  }
  if (previous.autoStateCenter && !current.autoStateCenter) saved.stateCenter = current.stateCenter;
  storage.setItem(MEMORY_KEY, JSON.stringify(formValues(saved)));
}

function initialMemory() {
  try {
    return { form: readMemory(window.localStorage), warning: "" };
  } catch {
    return { form: formValues(), warning: "浏览器不允许读取工作台记忆，本次使用默认值。" };
  }
}

export function useWorkbenchMemory() {
  const [initial] = useState(initialMemory);
  const [form, setForm] = useState(initial.form);
  const [warning, setWarning] = useState(initial.warning);
  const lastSaved = useRef(initial.form);

  useEffect(() => {
    if (form === lastSaved.current) return;
    try {
      saveChanges(window.localStorage, lastSaved.current, form);
      lastSaved.current = form;
      setWarning("");
    } catch {
      setWarning("浏览器无法保存工作台记忆，刷新后可能丢失本次填写的内容。");
    }
  }, [form]);

  function field(name) {
    return [form[name], (next) => setForm((prev) => ({
      ...prev,
      [name]: typeof next === "function" ? next(prev[name]) : next,
    }))];
  }

  function clear() {
    try {
      window.localStorage.removeItem(MEMORY_KEY);
    } catch {
      setWarning("无法清空工作台记忆，请检查浏览器的站点存储权限。");
      return false;
    }
    lastSaved.current = formValues();
    setForm(lastSaved.current);
    setWarning("");
    return true;
  }

  return { field, clear, warning };
}
