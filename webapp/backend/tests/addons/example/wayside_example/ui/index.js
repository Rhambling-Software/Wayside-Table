// The example add-on's pages, for the tests.
export function mount(element, { path, api, navigate, theme }) {
  const draw = (props) => {
    element.innerHTML = "<h1>From the add-on</h1><p></p><button class='btn' type='button'>Say hello</button>";
    element.querySelector("p").textContent = `${props.path} · ${props.theme}`;
    element.querySelector("button").onclick = async () => {
      element.querySelector("p").textContent = (await api("/api/addon/hello")).hello;
    };
  };
  draw({ path, theme });
  return { update: draw, unmount: () => element.replaceChildren(), navigate };
}
