// Thin API client. Types mirror backend Pydantic schemas.

export type Health = {
  status: string;
  provider_mode: string;
  embedding_model: string;
  llm_model: string;
};

export type IndexResponse = {
  repo_path: string;
  files_parsed: number;
  files_with_errors: number;
  services: string[];
  chunks_indexed: number;
  embedding_model: string;
  provider_mode: string;
  elapsed_seconds: number;
  errors: string[];
};

export type SourceChunk = {
  chunk_id: string;
  service: string | null;
  relative_path: string | null;
  qualname: string | null;
  start_line: number | null;
  end_line: number | null;
  distance: number | null;
  text: string;
};

export type QueryResponse = {
  question: string;
  answer: string;
  sources: SourceChunk[];
};

export type ServiceRow = {
  service: string;
  files: number;
  symbols: number;
  depends_on: string[];
  depended_on_by: string[];
  fan_out: number;
  fan_in: number;
};

export type GraphEdge = {
  source: string;
  target: string;
  weight: number;
  is_cycle?: boolean;
};

export type GraphResponse = {
  nodes: ServiceRow[];
  edges: GraphEdge[];
};

// ---- AST tree ----
// Mirrors backend AstFileRow / AstTreeNode / AstTreeResponse in schemas.py.

export type AstFileRow = {
  relative_path: string;
  service: string;
  language: string; // "python" | "go" | "java" | "javascript" | "typescript" | "c_sharp" | "other"
  symbol_count: number;
};

export type AstFilesResponse = { files: AstFileRow[] };

export type AstTreeNode = {
  id: string;
  kind: string; // module | class | function | import | if | for | while | try | with | return | raise | call | assign
  name: string;
  line: number | null;
  end_line: number | null; // 1-based inclusive; drives the drill-down
  children: AstTreeNode[];
};

export type AstTreeResponse = {
  file: string;
  service: string;
  language: string;
  root: AstTreeNode;
  truncated: boolean;
  max_nodes: number;
  parse_error?: string | null;
};

export type AstSourceResponse = {
  file: string;
  service: string;
  language: string;
  start_line: number;
  end_line: number;
  source: string;
  total_lines: number;
};

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status}: ${await res.text()}`);
  return res.json();
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path} -> ${res.status}: ${await res.text()}`);
  return res.json();
}

export type StreamCallbacks = {
  onSources?: (sources: SourceChunk[]) => void;
  onToken?: (text: string) => void;
  onDone?: () => void;
  onError?: (message: string) => void;
};

/**
 * POST /api/query/stream (Server-Sent Events).
 *
 * The backend emits three event types: `sources` (once, immediately),
 * `token` (many, as the LLM generates), and `done` (once, terminal).
 * We use fetch+ReadableStream rather than EventSource because EventSource
 * is GET-only and our payload is a JSON POST body.
 */
async function queryStream(
  question: string,
  top_k: number,
  service_filter: string | undefined,
  cb: StreamCallbacks,
): Promise<void> {
  const res = await fetch("/api/query/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, top_k, service_filter }),
  });
  if (!res.ok || !res.body) {
    const msg = `/api/query/stream -> ${res.status}: ${await res.text()}`;
    cb.onError?.(msg);
    throw new Error(msg);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buf = "";

  // Parse SSE frames delimited by blank lines: "event: X\ndata: <json>\n\n".
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });

    let idx: number;
    while ((idx = buf.indexOf("\n\n")) !== -1) {
      const frame = buf.slice(0, idx);
      buf = buf.slice(idx + 2);

      let event = "message";
      let data = "";
      for (const line of frame.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7).trim();
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (!data) continue;

      let parsed: unknown;
      try { parsed = JSON.parse(data); } catch { continue; }

      if (event === "sources") cb.onSources?.(parsed as SourceChunk[]);
      else if (event === "token") cb.onToken?.((parsed as { text: string }).text);
      else if (event === "done") cb.onDone?.();
      else if (event === "error") cb.onError?.((parsed as { message: string }).message);
    }
  }
}

export const api = {
  health: () => get<Health>("/health"),
  index: (repo_path?: string, reset = false) =>
    post<IndexResponse>("/api/index", { repo_path, reset }),
  query: (question: string, top_k = 6, service_filter?: string) =>
    post<QueryResponse>("/api/query", { question, top_k, service_filter }),
  queryStream: (
    question: string,
    top_k: number,
    service_filter: string | undefined,
    cb: StreamCallbacks,
  ) => queryStream(question, top_k, service_filter, cb),
  graph: () => get<GraphResponse>("/api/graph"),
  astFiles: (opts?: { service?: string; language?: string }) => {
    const p = new URLSearchParams();
    if (opts?.service) p.set("service", opts.service);
    if (opts?.language) p.set("language", opts.language);
    const qs = p.toString();
    return get<AstFilesResponse>(`/api/ast/files${qs ? `?${qs}` : ""}`);
  },
  astTree: (file: string, max_nodes = 400) => {
    const p = new URLSearchParams({ file, max_nodes: String(max_nodes) });
    return get<AstTreeResponse>(`/api/ast/tree?${p.toString()}`);
  },
  astSource: (file: string, start_line: number, end_line: number) => {
    const p = new URLSearchParams({
      file,
      start_line: String(start_line),
      end_line: String(end_line),
    });
    return get<AstSourceResponse>(`/api/ast/source?${p.toString()}`);
  },
};
