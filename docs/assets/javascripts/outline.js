(() => {
  const selector = '[data-md-component="toc"]';
  const label = link => link.textContent.trim().replace(/[_\s-]/g, "").toLowerCase();

  function toggle(button, expanded) {
    button.setAttribute("aria-expanded", String(expanded));
    button.nextElementSibling.hidden = !expanded;
  }

  const aliases = new WeakMap();

  function prepare(list) {
    const redirects = new Map();
    aliases.set(list, redirects);
    // Generated module and class headings can repeat their parent section.
    // Keep the section link and promote the distinct descendants in place.
    for (const link of list.querySelectorAll("a.md-nav__link")) {
      const item = link.parentElement;
      const parent = item.parentElement.closest("li");
      if (!parent || !list.contains(parent)) continue;
      const above = parent.querySelector(":scope > a");
      if (above && label(above) === label(link)) {
        redirects.set(link.hash, above);
        const children = item.querySelector(":scope > nav > ul");
        item.replaceWith(...(children ? Array.from(children.children) : []));
      }
    }

    for (const group of list.querySelectorAll("li > nav")) {
      if (!group.querySelector("a")) {
        group.remove();
        continue;
      }
      const link = group.previousElementSibling;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "docs-branch";
      button.setAttribute("aria-label", "Subsections of " + link.textContent.trim());
      group.before(button);
      toggle(button, false);
      button.addEventListener("click", () => toggle(button, group.hidden));
    }

    if (!list.querySelector(".docs-branch")) return;
    const reset = document.createElement("button");
    reset.type = "button";
    reset.className = "docs-collapse";
    reset.textContent = "Collapse all";
    reset.addEventListener("click", () => {
      for (const button of list.querySelectorAll('.docs-branch[aria-expanded="true"]')) {
        toggle(button, false);
      }
      list.querySelector(".docs-branch").focus();
    });
    list.before(reset);
  }

  function reveal(list, link) {
    for (let item = link?.parentElement; item && list.contains(item); item = item.parentElement) {
      if (item.matches("li")) {
        const button = item.querySelector(":scope > .docs-branch");
        if (button) toggle(button, true);
      }
    }
  }

  function showFragment() {
    if (!location.hash) return;
    for (const list of document.querySelectorAll(selector)) {
      const target = aliases.get(list)?.get(location.hash)
        ?? Array.from(list.querySelectorAll("a")).find(link => link.hash === location.hash);
      reveal(list, target);
    }
  }

  function mount() {
    const search = document.querySelector(".md-search__button");
    const find = document.querySelector(".docs-find");
    if (find && search) {
      find.hidden = false;
      find.onclick = () => search.click();
    }
    for (const list of document.querySelectorAll(selector)) {
      if (list.dataset.outline) continue;
      list.dataset.outline = "ready";
      prepare(list);
      list.addEventListener("click", event => reveal(list, event.target.closest("a")));
    }
    showFragment();
  }

  window.addEventListener("hashchange", showFragment);
  if (typeof document$ !== "undefined") document$.subscribe(mount);
  else mount();
})();
