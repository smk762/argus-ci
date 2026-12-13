// The label says USER node; this component does not parse a Dockerfile.
export const caption = "USER node";

export function blurb(): string {
  return "the image runs useradd in its final stage";
}
