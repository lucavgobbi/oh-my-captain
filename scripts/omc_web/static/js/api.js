async function call(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw { status: 0, code: "offline", message: "The server is not reachable." };
  }
  const text = await response.text();
  let body = null;
  try {
    body = JSON.parse(text);
  } catch {
    // refusals and crashes are plain text
  }
  if (response.ok && body !== null) return body;
  throw {
    status: response.status,
    code: body?.code ?? "failed",
    message: body?.message ?? (text || response.statusText),
  };
}

export const get = (path) => call(path);

export const post = (path, body) =>
  call(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
