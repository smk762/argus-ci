export function stageUser(lines: string[]): string {
  let user = "root";
  for (const line of lines) {
    const word = line.trim().split(/\s+/)[0]?.toUpperCase();
    if (word === "USER") {
      user = line.trim().split(/\s+/).slice(1).join(" ");
    }
    if (word === "FROM") {
      user = "root";
    }
  }
  return user;
}
