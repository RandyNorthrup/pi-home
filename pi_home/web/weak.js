"use strict";

let weakWords = "";

/** What to do when the Raspberry Pi gets too little power. `words`: sentences, or none if there is enough. */
function showWeak(words = []) {
  const box = document.getElementById("weak");
  box.hidden = !words.length;
  if (weakWords === words.join()) return;
  weakWords = words.join();
  box.querySelector("div").replaceChildren(...words.map((sentence) => {
    const line = document.createElement("p");
    line.textContent = sentence;
    return line;
  }));
}
