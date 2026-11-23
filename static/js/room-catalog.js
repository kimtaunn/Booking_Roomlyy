const catalog = document.querySelector("#room-catalog");

if (catalog) {
  const search = catalog.querySelector("#room-search");
  const typeFilter = catalog.querySelector("#room-type-filter");
  const capacityFilter = catalog.querySelector("#room-capacity-filter");
  const cards = [...document.querySelectorAll("[data-room-card]")];
  const count = document.querySelector("#room-count");
  const emptyState = document.querySelector("#room-filter-empty");

  function normalize(value) {
    return value
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLocaleLowerCase("vi");
  }

  function filterRooms() {
    const searchTerm = normalize(search.value.trim());
    const selectedType = typeFilter.value;
    const minimumCapacity = Number(capacityFilter.value) || 0;
    let visibleCount = 0;

    cards.forEach((card) => {
      const matchesSearch = normalize(card.textContent).includes(searchTerm);
      const matchesType = !selectedType || card.dataset.roomType === selectedType;
      const matchesCapacity = Number(card.dataset.roomCapacity) >= minimumCapacity;
      const isVisible = matchesSearch && matchesType && matchesCapacity;
      card.hidden = !isVisible;
      if (isVisible) visibleCount += 1;
    });

    count.textContent = `${visibleCount} / ${cards.length} không gian`;
    emptyState.hidden = visibleCount > 0;
  }

  search.addEventListener("input", filterRooms);
  typeFilter.addEventListener("change", filterRooms);
  capacityFilter.addEventListener("input", filterRooms);
}
