/**
 * The AI services the setup page offers by name (#1848).
 *
 * Choosing one fills in what the server needs to know: which kind of service
 * it is, and for a hosted one its address. The summary address is the one
 * requests go to, so Claude's and OpenAI's carry their path.
 *
 *   provider  what the server stores (`registry.py`)
 *   url       the address, for a service that has only one
 *   address   an example, for a service whose address is asked for
 *   needsKey  the service refuses a request without a key
 *   model     what the Model box starts with
 *   window    what the Context window box starts with
 */

export const TRANSCRIBERS = [
  { id: "whisper", label: "Whisper on your own server", provider: "local_whisper", address: "http://10.0.0.20:9000" },
  { id: "openai", label: "OpenAI", provider: "openai", url: "https://api.openai.com/v1", needsKey: true },
  { id: "groq", label: "Groq", provider: "openai", url: "https://api.groq.com/openai/v1", needsKey: true },
  { id: "assemblyai", label: "AssemblyAI", provider: "assemblyai", url: "https://api.assemblyai.com", needsKey: true },
  { id: "other", label: "Another service that works like OpenAI’s", provider: "openai", address: "https://example.com/v1" },
];

export const WRITERS = [
  {
    id: "claude",
    label: "Claude",
    provider: "anthropic",
    url: "https://api.anthropic.com/v1/messages",
    needsKey: true,
    model: "claude-sonnet-5-6",
    window: "1000000",
  },
  {
    id: "openai",
    label: "OpenAI",
    provider: "openai",
    url: "https://api.openai.com/v1/chat/completions",
    needsKey: true,
    modelHint: "gpt-6-luna",
  },
  { id: "ollama", label: "Ollama", provider: "ollama", address: "http://10.0.0.20:11434" },
  { id: "llamacpp", label: "llama.cpp, LM Studio or similar", provider: "llamacpp", address: "http://10.0.0.20:8080" },
  {
    id: "other",
    label: "Another service that works like OpenAI’s",
    provider: "openai",
    address: "https://example.com/v1/chat/completions",
  },
];

const hostOf = (url) => {
  try {
    return new URL(url).host.toLowerCase();
  } catch {
    return null;
  }
};

/** Which of *services* an address and a kind of service describe, or null for
 *  no address at all. */
export function serviceFor(services, url, provider) {
  if (!url) return null;
  const host = hostOf(url);
  return (
    services.find((s) => s.url && hostOf(s.url) === host) ??
    services.find((s) => !s.url && s.provider === provider) ??
    services.find((s) => s.provider === provider) ??
    services[services.length - 1]
  );
}
