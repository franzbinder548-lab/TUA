var appServiceWorkerRegistration = null;
if ("serviceWorker" in navigator) {
  appServiceWorkerRegistration = navigator.serviceWorker.register("/sw.js", {scope: "/"});
  appServiceWorkerRegistration.catch(function (error) {
    console.error("TUA offline support could not be started.", error);
  });
}

function updateNavBadge(selector, className, value, label) {
  var count = Math.max(0, Number(value) || 0);
  document.querySelectorAll(selector).forEach(function (link) {
    var badge = link.querySelector("." + className);
    if (!count) {
      if (badge) badge.remove();
      return;
    }
    if (!badge) {
      badge = document.createElement("b");
      badge.className = "nav-badge " + className;
      link.appendChild(badge);
    }
    badge.textContent = String(count);
    badge.setAttribute("aria-label", count + " unread " + label);
  });
}

function updateMessageBadges(count) {
  updateNavBadge("[data-message-nav]", "message-nav-badge", count, "messages");
}

function updateNotificationBadges(count) {
  updateNavBadge("[data-notification-nav]", "notification-nav-badge", count, "notifications");
}

function updateConversationUnread(conversationId, unreadCount) {
  document.querySelectorAll(".conversation-row[data-conversation-id]").forEach(function (row) {
    if (row.dataset.conversationId !== String(conversationId)) return;
    var count = Math.max(0, Number(unreadCount) || 0);
    var badge = row.querySelector(".conversation-unread-count");
    row.classList.toggle("unread", count > 0);
    if (!count) {
      if (badge) badge.remove();
      return;
    }
    if (!badge) {
      badge = document.createElement("span");
      badge.className = "conversation-unread-count";
      var time = row.querySelector("time");
      if (time) time.insertAdjacentElement("afterend", badge);
      else row.appendChild(badge);
    }
    badge.textContent = String(count);
    badge.setAttribute("aria-label", count + " unread messages");
  });
}

function updateConversationPreview(message) {
  var rows = document.querySelectorAll(".conversation-row[data-conversation-id]");
  rows.forEach(function (row) {
    if (row.dataset.conversationId !== String(message.conversation_id)) return;
    var preview = row.querySelector("small");
    if (preview) {
      preview.textContent = message.text || (message.image ? "📷 Photo" : (message.audio ? "🎤 Voice message" : "Message"));
    }
    var time = row.querySelector("time");
    if (time && message.created_at) time.textContent = message.created_at;
    updateConversationUnread(message.conversation_id, message.unread_conversation_count);
    var item = row.closest(".conversation-row-item");
    if (item && item.parentElement) item.parentElement.prepend(item);
  });
}

function appendLiveNotification(notification) {
  var list = document.querySelector(".notifications-list");
  if (!list || !notification || notification.id == null) return;
  var alreadyListed = Array.from(list.querySelectorAll("[data-notification-id]")).some(function (item) {
    return item.dataset.notificationId === String(notification.id);
  });
  if (alreadyListed) return;
  var emptyState = list.querySelector(".empty-card");
  if (emptyState) emptyState.remove();

  var target = new URL(notification.link || "/", window.location.origin);
  var row = document.createElement("a");
  row.className = Number(notification.unread_notifications) > 0 ? "notification-row unread" : "notification-row";
  row.dataset.notificationId = String(notification.id);
  row.href = target.origin === window.location.origin
    ? target.pathname + target.search + target.hash
    : "/notifications";
  var icon = document.createElement("div");
  icon.className = "notification-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = notification.type === "new_post" ? "▧"
    : notification.type === "comment" ? "◯"
      : notification.type === "match" ? "✦" : "♡";
  var content = document.createElement("div");
  var text = document.createElement("strong");
  text.textContent = notification.text || "New activity";
  var time = document.createElement("small");
  time.textContent = "Just now";
  content.append(text, time);
  row.append(icon, content);
  if (Number(notification.unread_notifications) > 0) {
    var dot = document.createElement("span");
    dot.className = "unread-dot";
    row.appendChild(dot);
  }
  list.prepend(row);
  var markReadButton = document.querySelector("[data-mark-read]");
  if (markReadButton) markReadButton.textContent = "Mark all as read";
}

var appSocket = typeof io !== "undefined" ? io({transports: ["websocket", "polling"]}) : null;
if (appSocket) {
  window.tuaSocket = appSocket;
  appSocket.on("connect", function () {
    var activeChat = document.querySelector(".chat-panel[data-conversation-id]");
    if (activeChat) {
      var conversationId = Number(activeChat.dataset.conversationId);
      appSocket.emit("join_conversation", {conversation_id: conversationId});
      if (document.visibilityState === "visible") {
        appSocket.emit("mark_conversation_read", {conversation_id: conversationId});
      }
    }
  });
  appSocket.on("unread_counts", function (counts) {
    updateMessageBadges(counts.unread_messages);
    updateNotificationBadges(counts.unread_notifications);
  });
  appSocket.on("conversation_message", function (message) {
    updateMessageBadges(message.unread_messages);
    updateConversationPreview(message);
  });
  appSocket.on("conversation_read", function (data) {
    updateMessageBadges(data.unread_messages);
    updateConversationUnread(data.conversation_id, data.unread_conversation_count);
  });
  appSocket.on("notification_created", function (notification) {
    updateNotificationBadges(notification.unread_notifications);
    appendLiveNotification(notification);
  });
  appSocket.on("connect_error", function (error) {
    console.warn("TUA live updates could not connect.", error.message);
  });
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "visible" || !appSocket.connected) return;
    appSocket.emit("sync_unread_counts");
    var activeChat = document.querySelector(".chat-panel[data-conversation-id]");
    if (activeChat) {
      appSocket.emit("mark_conversation_read", {
        conversation_id: Number(activeChat.dataset.conversationId),
      });
    }
  });
  window.addEventListener("focus", function () {
    if (appSocket.connected) appSocket.emit("sync_unread_counts");
  });
}

var installPrompt = null;
var installButtons = document.querySelectorAll("[data-pwa-install]");
var installHelp = document.querySelector("[data-install-help]");
var installInstructions = document.querySelector("[data-install-instructions]");
var installNowButton = document.querySelector("[data-install-now]");
var standaloneMode = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
var iosDevice = /iphone|ipad|ipod/i.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
var installPromptDelay = 20000;
var installPromptCooldown = 5 * 60 * 1000;
var installPromptStorageKey = "tua-install-prompt-at";
var installCompleteStorageKey = "tua-install-completed";
var installPromptTimer = null;

function setInstallButtonsVisible(visible) {
  installButtons.forEach(function (button) { button.hidden = !visible; });
}

function installationIsComplete() {
  return standaloneMode || window.navigator.standalone === true
    || localStorage.getItem(installCompleteStorageKey) === "true";
}

function updateInstallHelp() {
  if (!installHelp || !installInstructions) return;
  if (iosDevice) {
    installInstructions.textContent = "In Safari, tap Share, then choose Add to Home Screen to install TUA. Open it from your new home-screen icon.";
  } else if (installPrompt) {
    installInstructions.textContent = "Install TUA for a faster, full-screen experience and easy access to your conversations.";
  } else {
    installInstructions.textContent = "Open your browser’s menu and choose Install TUA or Add to Home Screen.";
  }
  if (installNowButton) installNowButton.textContent = "Install";
}

function showInstallHelp() {
  if (!installHelp || installationIsComplete()) return;
  updateInstallHelp();
  installHelp.hidden = false;
}

function scheduleInstallPrompt(delay) {
  if (!installHelp || installationIsComplete()) return;
  var promptAt = Number(localStorage.getItem(installPromptStorageKey));
  if (!Number.isFinite(promptAt) || promptAt <= 0) {
    promptAt = Date.now() + delay;
    localStorage.setItem(installPromptStorageKey, String(promptAt));
  }
  if (installPromptTimer) clearTimeout(installPromptTimer);
  installPromptTimer = setTimeout(function () {
    installPromptTimer = null;
    if (installationIsComplete() || !installHelp.hidden) return;
    showInstallHelp();
  }, Math.max(0, promptAt - Date.now()));
}

function postponeInstallPrompt() {
  if (!installHelp) return;
  installHelp.hidden = true;
  localStorage.setItem(installPromptStorageKey, String(Date.now() + installPromptCooldown));
  scheduleInstallPrompt(installPromptCooldown);
}

function markAppInstalled() {
  standaloneMode = true;
  installPrompt = null;
  localStorage.setItem(installCompleteStorageKey, "true");
  localStorage.removeItem(installPromptStorageKey);
  if (installPromptTimer) clearTimeout(installPromptTimer);
  installPromptTimer = null;
  setInstallButtonsVisible(false);
  if (installHelp) installHelp.hidden = true;
}

if (standaloneMode) {
  localStorage.setItem(installCompleteStorageKey, "true");
  localStorage.removeItem(installPromptStorageKey);
  setInstallButtonsVisible(false);
} else {
  if (iosDevice) setInstallButtonsVisible(true);
  scheduleInstallPrompt(installPromptDelay);
}

window.addEventListener("beforeinstallprompt", function (event) {
  event.preventDefault();
  installPrompt = event;
  setInstallButtonsVisible(true);
  updateInstallHelp();
});

window.addEventListener("appinstalled", markAppInstalled);

async function requestInstall() {
  if (!installPrompt) {
    showInstallHelp();
    return;
  }
  var promptEvent = installPrompt;
  installPrompt = null;
  try {
    await promptEvent.prompt();
    var choice = await promptEvent.userChoice;
    if (choice.outcome === "accepted") setInstallButtonsVisible(false);
  } catch (error) {
    console.error("TUA could not open the installation prompt.", error);
    showInstallHelp();
    return;
  }
  if (installHelp) installHelp.hidden = true;
  localStorage.setItem(installPromptStorageKey, String(Date.now() + installPromptCooldown));
  scheduleInstallPrompt(installPromptCooldown);
}

installButtons.forEach(function (button) {
  button.addEventListener("click", requestInstall);
});

if (installNowButton) installNowButton.addEventListener("click", function () {
  if (installPrompt) {
    requestInstall();
  } else {
    showInstallHelp();
    if (installInstructions && !iosDevice) {
      installInstructions.textContent = "This browser does not offer one-tap installation. Open its menu and choose Install TUA or Add to Home Screen.";
    }
  }
});
document.querySelectorAll("[data-close-install]").forEach(function (button) {
  button.addEventListener("click", postponeInstallPrompt);
});
if (installHelp) {
  installHelp.addEventListener("click", function (event) {
    if (event.target === installHelp) postponeInstallPrompt();
  });
}

document.querySelectorAll(".theme-toggle").forEach(function (button) {
  button.addEventListener("click", function () {
    var next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("tua-theme", next);
    var themeColor = document.querySelector('meta[name="theme-color"]');
    if (themeColor) themeColor.content = next === "dark" ? "#000000" : "#f7f8fc";
  });
});

document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
  button.addEventListener("click", function () {
    var field = button.closest(".password-field");
    var input = field && field.querySelector("input");
    if (!input) return;

    var visible = input.type === "password";
    input.type = visible ? "text" : "password";
    button.setAttribute("aria-pressed", String(visible));
    button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
    button.title = visible ? "Hide password" : "Show password";
  });
});

function bindImagePreview(inputSelector, previewSelector) {
  var input = document.querySelector(inputSelector);
  var previews = document.querySelectorAll(previewSelector);
  var objectUrl = null;
  if (!input || !previews.length) return;
  input.addEventListener("change", function () {
    var file = input.files[0];
    if (!file) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 25 * 1024 * 1024) {
      input.value = "";
      return;
    }
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = URL.createObjectURL(file);
    previews.forEach(function (preview) {
      preview.src = objectUrl;
    });
  });
}

bindImagePreview("#cover-upload-input", "#cover-upload-preview, [data-profile-cover-preview]");

function bindImageCropPreview(preview, imageSelector, xInput, yInput, additionalPreviews) {
  if (!preview || !xInput || !yInput) return;
  var getImage = function () {
    var image = preview.querySelector(imageSelector);
    return image && image.tagName === "IMG" ? image : null;
  };
  var clampPosition = function (position) {
    return Number.isFinite(position) ? Math.max(0, Math.min(100, Math.round(position))) : 50;
  };
  var setPosition = function (x, y) {
    var horizontal = clampPosition(x);
    var vertical = clampPosition(y);
    var objectPosition = horizontal + "% " + vertical + "%";
    xInput.value = String(horizontal);
    yInput.value = String(vertical);
    var image = getImage();
    if (image) image.style.objectPosition = objectPosition;
    (additionalPreviews || []).forEach(function (selector) {
      document.querySelectorAll(selector).forEach(function (relatedPreview) {
        relatedPreview.style.objectPosition = objectPosition;
      });
    });
  };
  var getOverflow = function () {
    var image = getImage();
    var bounds = preview.getBoundingClientRect();
    if (!image || !image.naturalWidth || !image.naturalHeight) return {x: 0, y: 0};
    var scale = Math.max(bounds.width / image.naturalWidth, bounds.height / image.naturalHeight);
    return {
      x: Math.max(0, image.naturalWidth * scale - bounds.width),
      y: Math.max(0, image.naturalHeight * scale - bounds.height)
    };
  };
  var drag = null;
  setPosition(Number(xInput.value), Number(yInput.value));
  preview.addEventListener("pointerdown", function (event) {
    if (event.button !== undefined && event.button !== 0) return;
    drag = {
      pointerId: event.pointerId,
      pointerX: event.clientX,
      pointerY: event.clientY,
      positionX: Number(xInput.value),
      positionY: Number(yInput.value)
    };
    preview.setPointerCapture(event.pointerId);
    preview.classList.add("is-dragging");
    event.preventDefault();
  });
  preview.addEventListener("pointermove", function (event) {
    if (!drag || event.pointerId !== drag.pointerId) return;
    var overflow = getOverflow();
    var deltaX = overflow.x ? (event.clientX - drag.pointerX) / overflow.x * 100 : 0;
    var deltaY = overflow.y ? (event.clientY - drag.pointerY) / overflow.y * 100 : 0;
    setPosition(drag.positionX - deltaX, drag.positionY - deltaY);
  });
  var finishDrag = function (event) {
    if (!drag || event.pointerId !== drag.pointerId) return;
    drag = null;
    preview.classList.remove("is-dragging");
  };
  preview.addEventListener("pointerup", finishDrag);
  preview.addEventListener("pointercancel", finishDrag);
  preview.addEventListener("keydown", function (event) {
    var step = event.shiftKey ? 10 : 2;
    var x = Number(xInput.value);
    var y = Number(yInput.value);
    if (event.key === "ArrowLeft") x -= step;
    else if (event.key === "ArrowRight") x += step;
    else if (event.key === "ArrowUp") y -= step;
    else if (event.key === "ArrowDown") y += step;
    else return;
    event.preventDefault();
    setPosition(x, y);
  });
}

bindImageCropPreview(
  document.querySelector("[data-cover-crop-preview]"),
  "#cover-upload-preview",
  document.querySelector("[data-cover-position-x]"),
  document.querySelector("[data-cover-position-y]"),
  ["[data-profile-cover-preview]"]
);

var imageCropModal = document.querySelector('[data-modal="image-crop-modal"]');
var imageCropStage = document.querySelector("#image-crop-stage");
var imageCropSource = document.querySelector("#image-crop-source");
var imageCropZoom = document.querySelector("#image-crop-zoom");
var imageCropZoomValue = document.querySelector("#image-crop-zoom-value");
var imageCropTitle = document.querySelector("#image-crop-title");
var imageCropError = document.querySelector("#image-crop-error");
var imageCropApplyButton = document.querySelector("#image-crop-apply");
var activeImageCrop = null;
var cropCenterX = 0.5;
var cropCenterY = 0.5;
var cropZoom = 1;
var cropLayout = null;
var cropDrag = null;
var committedCropFiles = new WeakMap();
var photoPreviewUrls = new WeakMap();

function setInputFile(input, file) {
  var transfer = new DataTransfer();
  if (file) transfer.items.add(file);
  input.files = transfer.files;
}

function cancelPendingImageCrop() {
  if (!activeImageCrop) return;
  var input = activeImageCrop.input;
  if (activeImageCrop.previousFile) {
    setInputFile(input, activeImageCrop.previousFile);
  } else {
    input.value = "";
  }
  URL.revokeObjectURL(activeImageCrop.sourceUrl);
  imageCropSource.removeAttribute("src");
  activeImageCrop = null;
  imageCropApplyButton.disabled = false;
}

function renderImageCrop() {
  if (!activeImageCrop || !imageCropSource.naturalWidth || !imageCropSource.naturalHeight) return;
  var bounds = imageCropStage.getBoundingClientRect();
  var cropSize = Math.min(imageCropSource.naturalWidth, imageCropSource.naturalHeight) / cropZoom;
  var scale = Math.min(bounds.width, bounds.height) / cropSize;
  var width = imageCropSource.naturalWidth * scale;
  var height = imageCropSource.naturalHeight * scale;
  var overflowX = Math.max(0, width - bounds.width);
  var overflowY = Math.max(0, height - bounds.height);
  imageCropSource.style.width = width + "px";
  imageCropSource.style.height = height + "px";
  imageCropSource.style.left = -overflowX * cropCenterX + "px";
  imageCropSource.style.top = -overflowY * cropCenterY + "px";
  cropLayout = {overflowX: overflowX, overflowY: overflowY};
}

function updatePhotoPreview(selector, file) {
  document.querySelectorAll(selector).forEach(function (preview) {
    var image = preview;
    if (image.tagName !== "IMG") {
      image = document.createElement("img");
      image.id = preview.id;
      image.className = preview.classList.contains("group-picture-placeholder")
        ? "group-picture-preview"
        : preview.className;
      image.alt = "Selected group picture preview";
      preview.replaceWith(image);
    }
    var previousUrl = photoPreviewUrls.get(image);
    if (previousUrl) URL.revokeObjectURL(previousUrl);
    var previewUrl = URL.createObjectURL(file);
    photoPreviewUrls.set(image, previewUrl);
    image.src = previewUrl;
  });
}

function openImageCrop(input, previewSelectors, shape, title) {
  var file = input.files && input.files[0];
  if (!file) return;
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 25 * 1024 * 1024) {
    var previousFile = committedCropFiles.get(input);
    if (previousFile) setInputFile(input, previousFile);
    else input.value = "";
    window.alert(file.size > 25 * 1024 * 1024
      ? "Choose a photo smaller than 25 MB."
      : "Choose a JPG, PNG, or WebP photo.");
    return;
  }
  if (typeof DataTransfer === "undefined") {
    input.value = "";
    window.alert("Photo cropping is not supported in this browser.");
    return;
  }
  activeImageCrop = {
    input: input,
    previewSelectors: previewSelectors,
    previousFile: committedCropFiles.get(input) || null,
    sourceUrl: URL.createObjectURL(file)
  };
  cropCenterX = 0.5;
  cropCenterY = 0.5;
  cropZoom = 1;
  cropLayout = null;
  imageCropZoom.value = "1";
  imageCropZoomValue.textContent = "100%";
  imageCropTitle.textContent = title;
  imageCropError.hidden = true;
  imageCropStage.classList.toggle("is-avatar", shape === "avatar");
  imageCropStage.classList.toggle("is-group-picture", shape === "group");
  imageCropModal.hidden = false;
  syncModalState();
  imageCropApplyButton.disabled = true;
  imageCropSource.onload = function () {
    renderImageCrop();
    imageCropApplyButton.disabled = false;
  };
  imageCropSource.onerror = function () {
    imageCropError.textContent = "This photo could not be previewed. Choose another image.";
    imageCropError.hidden = false;
  };
  imageCropSource.src = activeImageCrop.sourceUrl;
  imageCropStage.focus();
}

function applyImageCrop() {
  if (!activeImageCrop) return;
  if (!imageCropSource.naturalWidth || !imageCropSource.naturalHeight) {
    imageCropError.textContent = "Wait for the photo preview to finish loading.";
    imageCropError.hidden = false;
    return;
  }
  var crop = activeImageCrop;
  var cropSize = Math.min(imageCropSource.naturalWidth, imageCropSource.naturalHeight) / cropZoom;
  var sourceX = (imageCropSource.naturalWidth - cropSize) * cropCenterX;
  var sourceY = (imageCropSource.naturalHeight - cropSize) * cropCenterY;
  var canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 512;
  var context = canvas.getContext("2d");
  if (!context) {
    imageCropError.textContent = "The photo crop could not be created in this browser.";
    imageCropError.hidden = false;
    return;
  }
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(imageCropSource, sourceX, sourceY, cropSize, cropSize, 0, 0, canvas.width, canvas.height);
  imageCropApplyButton.disabled = true;
  canvas.toBlob(function (blob) {
    if (activeImageCrop !== crop) return;
    imageCropApplyButton.disabled = false;
    if (!blob) {
      imageCropError.textContent = "The photo crop could not be created. Please try again.";
      imageCropError.hidden = false;
      return;
    }
    var baseName = crop.input.files[0].name.replace(/\.[^.]+$/, "") || "photo";
    var croppedFile = new File([blob], baseName + "-cropped.jpg", {type: "image/jpeg", lastModified: Date.now()});
    setInputFile(crop.input, croppedFile);
    committedCropFiles.set(crop.input, croppedFile);
    crop.previewSelectors.forEach(function (selector) {
      updatePhotoPreview(selector, croppedFile);
    });
    URL.revokeObjectURL(crop.sourceUrl);
    imageCropSource.removeAttribute("src");
    activeImageCrop = null;
    imageCropModal.hidden = true;
    syncModalState();
    crop.input.focus();
  }, "image/jpeg", 0.92);
}

if (imageCropZoom) {
  imageCropZoom.addEventListener("input", function () {
    cropZoom = Number(imageCropZoom.value);
    imageCropZoomValue.textContent = Math.round(cropZoom * 100) + "%";
    renderImageCrop();
  });
}
if (imageCropStage) {
  imageCropStage.addEventListener("pointerdown", function (event) {
    if (!activeImageCrop || (event.button !== undefined && event.button !== 0)) return;
    cropDrag = {pointerId: event.pointerId, x: event.clientX, y: event.clientY, centerX: cropCenterX, centerY: cropCenterY};
    imageCropStage.setPointerCapture(event.pointerId);
    imageCropStage.classList.add("is-dragging");
    event.preventDefault();
  });
  imageCropStage.addEventListener("pointermove", function (event) {
    if (!cropDrag || event.pointerId !== cropDrag.pointerId || !cropLayout) return;
    cropCenterX = cropLayout.overflowX
      ? Math.max(0, Math.min(1, cropDrag.centerX - (event.clientX - cropDrag.x) / cropLayout.overflowX))
      : cropDrag.centerX;
    cropCenterY = cropLayout.overflowY
      ? Math.max(0, Math.min(1, cropDrag.centerY - (event.clientY - cropDrag.y) / cropLayout.overflowY))
      : cropDrag.centerY;
    renderImageCrop();
  });
  var finishCropDrag = function (event) {
    if (!cropDrag || event.pointerId !== cropDrag.pointerId) return;
    cropDrag = null;
    imageCropStage.classList.remove("is-dragging");
  };
  imageCropStage.addEventListener("pointerup", finishCropDrag);
  imageCropStage.addEventListener("pointercancel", finishCropDrag);
  imageCropStage.addEventListener("keydown", function (event) {
    var step = event.shiftKey ? 0.1 : 0.02;
    if (event.key === "ArrowLeft") cropCenterX -= step;
    else if (event.key === "ArrowRight") cropCenterX += step;
    else if (event.key === "ArrowUp") cropCenterY -= step;
    else if (event.key === "ArrowDown") cropCenterY += step;
    else return;
    event.preventDefault();
    cropCenterX = Math.max(0, Math.min(1, cropCenterX));
    cropCenterY = Math.max(0, Math.min(1, cropCenterY));
    renderImageCrop();
  });
  imageCropStage.addEventListener("keyup", function (event) {
    if (event.key === "Escape" && activeImageCrop) {
      event.stopPropagation();
      closeModal(imageCropModal);
    }
  });
}
window.addEventListener("resize", renderImageCrop);
if (imageCropApplyButton) imageCropApplyButton.addEventListener("click", applyImageCrop);
var avatarUploadInput = document.querySelector("#avatar-upload-input");
if (avatarUploadInput) {
  avatarUploadInput.addEventListener("change", function () {
    openImageCrop(avatarUploadInput, ["#avatar-upload-preview", "[data-profile-avatar-preview]"], "avatar", "Crop profile picture");
  });
}

var profileNameInput = document.querySelector("[data-profile-name-input]");
var profileNamePreview = document.querySelector("[data-profile-name-preview]");
var profileUsernameInput = document.querySelector("[data-profile-username-input]");
var profileUsernamePreview = document.querySelector("[data-profile-username-preview]");
var profileBioInput = document.querySelector("[data-profile-bio-input]");
var profileBioPreview = document.querySelector("[data-profile-bio-preview]");
if (profileNameInput && profileNamePreview) {
  profileNameInput.addEventListener("input", function () {
    profileNamePreview.textContent = profileNameInput.value || "Your name";
  });
}
if (profileUsernameInput && profileUsernamePreview) {
  profileUsernameInput.addEventListener("input", function () {
    profileUsernamePreview.textContent = profileUsernameInput.value || "username";
  });
}
if (profileBioInput && profileBioPreview) {
  profileBioInput.addEventListener("input", function () {
    profileBioPreview.textContent = profileBioInput.value || "Your bio will appear here.";
  });
}

var createMenu = document.querySelector("[data-create-popup]");
var createButton = document.querySelector("[data-create-menu]");
var postForm = document.querySelector("#create-post-form");
var postImageInput = document.querySelector("#post-image");
var postImagePreview = document.querySelector("#post-image-preview");
var postMediaPanel = document.querySelector("#post-media-panel");
var postCaption = document.querySelector("#post-caption");
var postCaptionCount = document.querySelector("#post-caption-count");
var postPublishButton = document.querySelector(".post-modal-header .post-publish-button");
var postUploadError = document.querySelector("#post-upload-error");
var postUploadStatus = document.querySelector("#post-upload-status");
var postChangePhoto = document.querySelector("#post-change-photo");
var postPreviewUrl = null;

function syncModalState() {
  document.body.classList.toggle("modal-open", Boolean(document.querySelector(".modal-backdrop:not([hidden])")));
}

function showPostError(message) {
  if (!postUploadError) return;
  postUploadError.textContent = message;
  postUploadError.hidden = !message;
}

function clearPostPreview() {
  if (postPreviewUrl) URL.revokeObjectURL(postPreviewUrl);
  postPreviewUrl = null;
  if (postImagePreview) {
    postImagePreview.removeAttribute("src");
    postImagePreview.hidden = true;
  }
  if (postChangePhoto) postChangePhoto.hidden = true;
  if (postForm) postForm.classList.remove("has-photo");
  if (postPublishButton) postPublishButton.disabled = true;
  if (postUploadStatus) postUploadStatus.textContent = "Select a photo to enable Post";
}

function resetPostComposer() {
  if (!postForm) return;
  postForm.reset();
  clearPostPreview();
  showPostError("");
  if (postCaptionCount) postCaptionCount.textContent = "0/2,200";
}

function selectPostPhoto(file) {
  if (!file) return;
  var allowedTypes = ["image/jpeg", "image/png", "image/webp"];
  if ((file.type && !allowedTypes.includes(file.type)) || file.size > 25 * 1024 * 1024) {
    postImageInput.value = "";
    clearPostPreview();
    showPostError(file.size > 25 * 1024 * 1024
      ? "Choose a photo smaller than 25 MB."
      : "Choose a JPG, PNG, or WebP photo.");
    return;
  }
  showPostError("");
  if (postPreviewUrl) URL.revokeObjectURL(postPreviewUrl);
  postPreviewUrl = URL.createObjectURL(file);
  postImagePreview.src = postPreviewUrl;
  postImagePreview.hidden = false;
  postChangePhoto.hidden = false;
  postForm.classList.add("has-photo");
  postPublishButton.disabled = false;
  postUploadStatus.textContent = "Photo ready to post";
}

function closeModal(backdrop) {
  if (!backdrop || (postForm && postForm.classList.contains("is-uploading"))) return;
  if (backdrop.dataset.modal === "image-crop-modal") cancelPendingImageCrop();
  backdrop.hidden = true;
  if (backdrop.dataset.modal === "post-modal") resetPostComposer();
  if (backdrop.dataset.modal === "event-modal" && eventForm) {
    eventForm.reset();
    clearEventCoverPreview();
    if (eventFormError) eventFormError.hidden = true;
    var eventSubmitButton = eventForm.querySelector('button[type="submit"]');
    if (eventSubmitButton) eventSubmitButton.disabled = false;
  }
  if (backdrop.dataset.modal === "edit-event-modal" && editEventForm) {
    editEventForm.reset();
    resetEditEventPhotoPreview();
    if (editEventFormError) editEventFormError.hidden = true;
    var editEventSubmitButton = editEventForm.querySelector('button[type="submit"]');
    if (editEventSubmitButton) editEventSubmitButton.disabled = false;
  }
  syncModalState();
}

if (createButton) {
  createButton.addEventListener("click", function (event) {
    event.stopPropagation();
    createMenu.classList.toggle("open");
  });
}
document.addEventListener("click", function (event) {
  if (createMenu && !createMenu.contains(event.target) && event.target !== createButton) {
    createMenu.classList.remove("open");
  }
});

document.querySelectorAll("[data-open-modal]").forEach(function (button) {
  button.addEventListener("click", function () {
    var modal = document.querySelector('[data-modal="' + button.dataset.openModal + '"]');
    if (modal) modal.hidden = false;
    if (createMenu) createMenu.classList.remove("open");
    syncModalState();
  });
});
document.querySelectorAll("[data-close-modal]").forEach(function (button) {
  button.addEventListener("click", function () {
    closeModal(button.closest(".modal-backdrop"));
  });
});
document.querySelectorAll(".modal-backdrop").forEach(function (backdrop) {
  backdrop.addEventListener("click", function (event) {
    if (event.target === backdrop) closeModal(backdrop);
  });
});
var pictureViewerModal = document.querySelector('[data-modal="picture-viewer"]');
var pictureViewerImage = document.querySelector("#picture-viewer-image");
document.addEventListener("click", function (event) {
  if (!(event.target instanceof Element)) return;
  var image = event.target.closest("img[data-view-picture]");
  if (!image || !pictureViewerModal || !pictureViewerImage) return;
  event.preventDefault();
  event.stopPropagation();
  pictureViewerImage.src = image.currentSrc || image.src;
  pictureViewerImage.alt = image.alt || "Profile or group picture";
  pictureViewerModal.hidden = false;
  pictureViewerModal.querySelector(".picture-viewer-close").focus();
  syncModalState();
});
document.addEventListener("keydown", function (event) {
  if ((event.key !== "Enter" && event.key !== " ") || !(event.target instanceof HTMLImageElement)) return;
  if (!event.target.matches('img[data-view-picture][tabindex="0"]')) return;
  event.preventDefault();
  event.target.click();
});
document.addEventListener("keydown", function (event) {
  if (event.key === "Escape") {
    if (pictureViewerModal && !pictureViewerModal.hidden) {
      closeModal(pictureViewerModal);
    } else if (profileCommentSheet && profileCommentSheet.dataset.open === "true") {
      closeProfileCommentSheet();
    } else {
      closeModal(document.querySelector(".modal-backdrop:not([hidden])"));
    }
  }
});

async function api(path, data, method) {
  var options = {method: method || "POST"};
  if (data instanceof FormData) {
    options.body = data;
  } else if (data) {
    options.headers = {"Content-Type": "application/json"};
    options.body = JSON.stringify(data);
  }
  var response = await fetch(path, options);
  if (!response.ok) {
    var payload = await response.json().catch(function () { return {}; });
    throw new Error(payload.error || (response.status === 413
      ? "The upload is too large. Choose a smaller image."
      : "Request failed"));
  }
  return response.json();
}

var pushSettings = document.querySelector("[data-push-settings]");
if (pushSettings) {
  var pushStatus = pushSettings.querySelector("[data-push-status]");
  var enablePushButton = pushSettings.querySelector("[data-enable-push]");
  var disablePushButton = pushSettings.querySelector("[data-disable-push]");
  var pushConfig = null;
  var pushRegistration = null;

  enablePushButton.disabled = true;

  function setPushStatus(message) {
    pushStatus.textContent = message;
  }

  function decodePushKey(value) {
    var padded = value + "=".repeat((4 - value.length % 4) % 4);
    var decoded = atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
    var bytes = new Uint8Array(decoded.length);
    for (var index = 0; index < decoded.length; index += 1) {
      bytes[index] = decoded.charCodeAt(index);
    }
    return bytes;
  }

  async function refreshPushSettings() {
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
      enablePushButton.disabled = true;
      setPushStatus("This browser does not support device notifications.");
      return;
    }
    try {
      pushRegistration = await appServiceWorkerRegistration;
      var subscription = await pushRegistration.pushManager.getSubscription();
      var enabled = false;
      if (subscription) {
        var status = await api(
          "/api/push/subscriptions?endpoint=" + encodeURIComponent(subscription.endpoint),
          null,
          "GET"
        );
        enabled = status.subscribed;
      }
      enablePushButton.hidden = enabled;
      disablePushButton.hidden = !enabled;
      pushConfig = await api("/api/push/config", null, "GET");
      if (!pushConfig.enabled) {
        enablePushButton.disabled = true;
        setPushStatus("Device notifications are not configured on this server yet.");
        return;
      }
      enablePushButton.disabled = false;
      setPushStatus(enabled
        ? "Notifications are enabled on this device."
        : Notification.permission === "denied"
          ? "Notifications are blocked by your browser. Allow them in its site settings to continue."
          : "Choose whether TUA can send notifications to this device.");
    } catch (error) {
      enablePushButton.disabled = true;
      setPushStatus(error.message || "Could not check device notification settings.");
    }
  }

  enablePushButton.addEventListener("click", async function () {
    enablePushButton.disabled = true;
    try {
      if (!pushConfig || !pushConfig.enabled) {
        setPushStatus("Device notifications are not configured on this server yet.");
        return;
      }
      var permission = await Notification.requestPermission();
      if (permission !== "granted") {
        setPushStatus(permission === "denied"
          ? "Notifications are blocked by your browser. Allow them in its site settings to continue."
          : "Notifications were not enabled.");
        return;
      }
      pushRegistration = pushRegistration || await appServiceWorkerRegistration;
      var subscription = await pushRegistration.pushManager.getSubscription();
      if (!subscription) {
        subscription = await pushRegistration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: decodePushKey(pushConfig.public_key)
        });
      }
      try {
        await api("/api/push/subscriptions", subscription.toJSON());
      } catch (error) {
        await subscription.unsubscribe();
        throw error;
      }
      setPushStatus("Notifications are enabled on this device.");
      enablePushButton.hidden = true;
      disablePushButton.hidden = false;
    } catch (error) {
      setPushStatus(error.message || "Could not enable device notifications.");
    } finally {
      enablePushButton.disabled = false;
    }
  });

  disablePushButton.addEventListener("click", async function () {
    disablePushButton.disabled = true;
    try {
      pushRegistration = pushRegistration || await appServiceWorkerRegistration;
      var subscription = await pushRegistration.pushManager.getSubscription();
      if (subscription) {
        await api("/api/push/subscriptions", {endpoint: subscription.endpoint}, "DELETE");
        await subscription.unsubscribe();
      }
      setPushStatus("Notifications are turned off on this device.");
      disablePushButton.hidden = true;
      enablePushButton.hidden = false;
    } catch (error) {
      setPushStatus(error.message || "Could not turn off device notifications.");
    } finally {
      disablePushButton.disabled = false;
    }
  });

  refreshPushSettings();
}

var groupChatForm = document.querySelector("#group-chat-form");
var groupUserSearch = document.querySelector("#group-user-search");
var groupUserResults = document.querySelector("#group-user-results");
var groupSelectedUsers = document.querySelector("#group-selected-users");
var groupChatError = document.querySelector("#group-chat-error");
var groupMemberChoices = new Map();
var selectedGroupMembers = new Map();
var groupSearchTimer = null;
var groupSearchRequest = 0;

function renderGroupMembers() {
  groupSelectedUsers.replaceChildren();
  selectedGroupMembers.forEach(function (person, id) {
    var chip = document.createElement("button");
    chip.type = "button";
    chip.className = "group-selected-user";
    chip.setAttribute("aria-label", "Remove " + person.name);
    chip.textContent = person.name + " ×";
    chip.addEventListener("click", function () {
      selectedGroupMembers.delete(id);
      renderGroupMembers();
      renderGroupPeople();
    });
    groupSelectedUsers.appendChild(chip);
  });
}

function renderGroupPeople(people) {
  if (people) {
    groupMemberChoices.clear();
    people.forEach(function (person) { groupMemberChoices.set(person.id, person); });
  }
  groupUserResults.replaceChildren();
  if (!groupMemberChoices.size) {
    var empty = document.createElement("p");
    empty.textContent = "No people found.";
    groupUserResults.appendChild(empty);
    return;
  }
  groupMemberChoices.forEach(function (person, id) {
    var option = document.createElement("button");
    option.type = "button";
    option.className = "group-member-option";
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", String(selectedGroupMembers.has(id)));
    var avatar = document.createElement("img");
    avatar.src = person.avatar;
    avatar.alt = "";
    var details = document.createElement("span");
    var name = document.createElement("strong");
    name.textContent = person.name;
    var username = document.createElement("small");
    username.textContent = "@" + person.username;
    details.appendChild(name);
    details.appendChild(username);
    var check = document.createElement("span");
    check.className = "group-member-check";
    check.textContent = selectedGroupMembers.has(id) ? "✓" : "+";
    option.appendChild(avatar);
    option.appendChild(details);
    option.appendChild(check);
    option.addEventListener("click", function () {
      if (selectedGroupMembers.has(id)) selectedGroupMembers.delete(id);
      else selectedGroupMembers.set(id, person);
      renderGroupMembers();
      renderGroupPeople();
    });
    groupUserResults.appendChild(option);
  });
}

async function loadGroupPeople() {
  if (!groupUserResults || !groupUserSearch) return;
  var requestId = ++groupSearchRequest;
  groupUserResults.textContent = "Searching…";
  try {
    var people = await api("/api/messages/people?q=" + encodeURIComponent(groupUserSearch.value.trim()), null, "GET");
    if (requestId === groupSearchRequest) renderGroupPeople(people);
  } catch (error) {
    if (requestId === groupSearchRequest) groupUserResults.textContent = error.message;
  }
}

document.querySelectorAll('[data-open-modal="group-chat-modal"]').forEach(function (button) {
  button.addEventListener("click", loadGroupPeople);
});
if (groupUserSearch) {
  groupUserSearch.addEventListener("input", function () {
    window.clearTimeout(groupSearchTimer);
    groupSearchTimer = window.setTimeout(loadGroupPeople, 180);
  });
}
if (groupChatForm) {
  groupChatForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    groupChatError.hidden = true;
    if (selectedGroupMembers.size < 1) {
      groupChatError.textContent = "Choose at least one person for the group.";
      groupChatError.hidden = false;
      return;
    }
    var submit = groupChatForm.querySelector('button[type="submit"]');
    submit.disabled = true;
    try {
      var result = await api("/api/messages/groups", {
        title: groupChatForm.querySelector('[name="title"]').value.trim(),
        user_ids: Array.from(selectedGroupMembers.keys())
      });
      window.location.href = "/messages/" + result.id;
    } catch (error) {
      groupChatError.textContent = error.message;
      groupChatError.hidden = false;
    } finally {
      submit.disabled = false;
    }
  });
}

var groupManagementModal = document.querySelector('[data-modal="manage-group-modal"]');
var groupManageSearch = document.querySelector("#group-manage-search");
var groupManageResults = document.querySelector("#group-manage-results");
var groupManageError = document.querySelector("#group-manage-error");
var groupManageSearchTimer = null;
var groupManageSearchRequest = 0;

function renderGroupManagePeople(people) {
  var existingIds = new Set(Array.from(document.querySelectorAll("[data-group-member-id]")).map(function (member) {
    return Number(member.dataset.groupMemberId);
  }));
  var availablePeople = people.filter(function (person) { return !existingIds.has(person.id); });
  groupManageResults.replaceChildren();
  if (!availablePeople.length) {
    var empty = document.createElement("p");
    empty.textContent = "No available people found.";
    groupManageResults.appendChild(empty);
    return;
  }
  availablePeople.forEach(function (person) {
    var option = document.createElement("button");
    option.type = "button";
    option.className = "group-member-option";
    option.setAttribute("role", "option");
    var avatar = document.createElement("img");
    avatar.src = person.avatar;
    avatar.alt = "";
    var details = document.createElement("span");
    var name = document.createElement("strong");
    name.textContent = person.name;
    var username = document.createElement("small");
    username.textContent = "@" + person.username;
    details.appendChild(name);
    details.appendChild(username);
    var add = document.createElement("span");
    add.className = "group-member-check";
    add.textContent = "+";
    option.appendChild(avatar);
    option.appendChild(details);
    option.appendChild(add);
    option.addEventListener("click", async function () {
      option.disabled = true;
      groupManageError.hidden = true;
      try {
        await api("/api/messages/groups/" + groupManagementModal.dataset.groupId + "/members", {
          user_id: person.id
        });
        window.location.reload();
      } catch (error) {
        groupManageError.textContent = error.message;
        groupManageError.hidden = false;
        option.disabled = false;
      }
    });
    groupManageResults.appendChild(option);
  });
}

async function loadGroupManagePeople() {
  if (!groupManagementModal || !groupManageSearch || !groupManageResults) return;
  var requestId = ++groupManageSearchRequest;
  groupManageResults.textContent = "Searching…";
  try {
    var people = await api("/api/messages/people?q=" + encodeURIComponent(groupManageSearch.value.trim()), null, "GET");
    if (requestId === groupManageSearchRequest) renderGroupManagePeople(people);
  } catch (error) {
    if (requestId === groupManageSearchRequest) groupManageResults.textContent = error.message;
  }
}

document.querySelectorAll('[data-open-modal="manage-group-modal"]').forEach(function (button) {
  button.addEventListener("click", loadGroupManagePeople);
});
if (groupManageSearch) {
  groupManageSearch.addEventListener("input", function () {
    window.clearTimeout(groupManageSearchTimer);
    groupManageSearchTimer = window.setTimeout(loadGroupManagePeople, 180);
  });
}
document.querySelectorAll("[data-remove-group-member]").forEach(function (button) {
  button.addEventListener("click", async function () {
    var member = button.closest(".group-manage-member");
    var memberName = member.querySelector("strong").textContent;
    if (!window.confirm("Remove " + memberName + " from this group?")) return;
    button.disabled = true;
    try {
      await api(
        "/api/messages/groups/" + groupManagementModal.dataset.groupId + "/members/" + button.dataset.userId,
        null,
        "DELETE"
      );
      window.location.reload();
    } catch (error) {
      groupManageError.textContent = error.message;
      groupManageError.hidden = false;
      button.disabled = false;
    }
  });
});

var groupPictureForm = document.querySelector("#group-picture-form");
var groupPictureError = document.querySelector("#group-picture-error");
if (groupPictureForm) {
  var groupPictureInput = groupPictureForm.querySelector('[name="image"]');
  groupPictureInput.addEventListener("change", function () {
    openImageCrop(groupPictureInput, ["#group-picture-preview"], "group", "Crop group picture");
  });
  groupPictureForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    groupPictureError.hidden = true;
    var submit = groupPictureForm.querySelector('button[type="submit"]');
    submit.disabled = true;
    try {
      await api(
        "/api/messages/groups/" + groupManagementModal.dataset.groupId + "/picture",
        new FormData(groupPictureForm)
      );
      window.location.reload();
    } catch (error) {
      groupPictureError.textContent = error.message;
      groupPictureError.hidden = false;
      submit.disabled = false;
    }
  });
}

var deleteGroupButton = document.querySelector("#delete-group");
var deleteGroupError = document.querySelector("#delete-group-error");
if (deleteGroupButton) {
  deleteGroupButton.addEventListener("click", async function () {
    if (!window.confirm("Permanently delete this group, its messages, and its picture?")) return;
    deleteGroupButton.disabled = true;
    try {
      await api("/api/messages/groups/" + groupManagementModal.dataset.groupId, null, "DELETE");
      window.location.href = "/messages";
    } catch (error) {
      deleteGroupError.textContent = error.message;
      deleteGroupError.hidden = false;
      deleteGroupButton.disabled = false;
    }
  });
}

document.querySelectorAll("[data-confirm-account-deactivate]").forEach(function (form) {
  form.addEventListener("submit", function (event) {
    if (!window.confirm("Deactivate your account? Your content will be hidden until you log in again.")) {
      event.preventDefault();
    }
  });
});
document.querySelectorAll("[data-confirm-account-delete]").forEach(function (form) {
  form.addEventListener("submit", function (event) {
    if (!window.confirm("Permanently delete your account and authored content? This cannot be undone.")) {
      event.preventDefault();
    }
  });
});

var editPostModal = document.querySelector('[data-modal="edit-post-modal"]');
var editPostForm = document.querySelector("#edit-post-form");
var editPostError = document.querySelector("#edit-post-error");

function openPostEditor(postId, caption, location) {
  if (!editPostModal || !editPostForm) return;
  editPostForm.dataset.postId = postId;
  editPostForm.querySelector('[name="text"]').value = caption || "";
  editPostForm.querySelector('[name="location"]').value = location || "";
  editPostError.textContent = "";
  editPostError.hidden = true;
  editPostModal.hidden = false;
  syncModalState();
  editPostForm.querySelector('[name="text"]').focus();
}

function updatePostCardContent(card, caption, location) {
  var captionElement = card.querySelector(".post-caption");
  var hashtagsElement = card.querySelector(".post-hashtags");
  var locationElement = card.querySelector(".post-location");
  var footer = card.querySelector("footer");

  if (caption) {
    if (!captionElement) {
      captionElement = document.createElement("p");
      captionElement.className = "post-caption";
      card.insertBefore(captionElement, hashtagsElement || locationElement || footer);
    }
    captionElement.textContent = caption;
  } else if (captionElement) {
    captionElement.remove();
  }

  var tags = caption.match(/(?<!\w)#[\w]{1,50}/gu) || [];
  if (tags.length) {
    if (!hashtagsElement) {
      hashtagsElement = document.createElement("div");
      hashtagsElement.className = "post-hashtags";
      card.insertBefore(hashtagsElement, locationElement || footer);
    }
    hashtagsElement.replaceChildren();
    tags.forEach(function (tag) {
      var chip = document.createElement("span");
      chip.textContent = tag;
      hashtagsElement.appendChild(chip);
    });
  } else if (hashtagsElement) {
    hashtagsElement.remove();
  }

  if (location) {
    if (!locationElement) {
      locationElement = document.createElement("small");
      locationElement.className = "post-location";
      card.insertBefore(locationElement, footer);
    }
    locationElement.textContent = "⌖ " + location;
  } else if (locationElement) {
    locationElement.remove();
  }
}

function updateRenderedPost(postId, caption, location) {
  document.querySelectorAll(".post-card[data-post-id]").forEach(function (card) {
    if (card.dataset.postId !== String(postId)) return;
    card.dataset.caption = caption;
    card.dataset.location = location;
    updatePostCardContent(card, caption, location);
  });
  document.querySelectorAll("[data-post-id]").forEach(function (element) {
    if (element.dataset.postId !== String(postId)) return;
    if (!element.matches("[data-profile-post], [data-open-post-comments]")) return;
    element.dataset.caption = caption;
    element.dataset.location = location;
    if (element.matches("[data-profile-post]")) {
      element.setAttribute("aria-label", "View photo post by " + element.dataset.author + ": " + (caption || "Photo post"));
      var image = element.querySelector("img");
      if (image) image.alt = caption || "Photo post";
    }
  });
}

if (editPostForm) {
  editPostForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    var submit = editPostForm.querySelector('button[type="submit"]');
    var caption = editPostForm.querySelector('[name="text"]').value.trim();
    var location = editPostForm.querySelector('[name="location"]').value.trim();
    submit.disabled = true;
    editPostError.textContent = "";
    editPostError.hidden = true;
    try {
      var result = await api("/api/posts/" + editPostForm.dataset.postId, {
        text: caption,
        location: location
      }, "PATCH");
      updateRenderedPost(result.id, result.text, result.location);
      closeModal(editPostModal);
    } catch (error) {
      editPostError.textContent = error.message;
      editPostError.hidden = false;
    } finally {
      submit.disabled = false;
    }
  });
}

function addPostOwnerActions(card, postId, caption, location) {
  var footer = card.querySelector("footer");
  if (!footer || footer.querySelector(".post-owner-actions")) return;
  var actions = document.createElement("span");
  actions.className = "post-owner-actions";

  var edit = document.createElement("button");
  edit.type = "button";
  edit.textContent = "Edit";
  edit.setAttribute("aria-label", "Edit post");
  edit.addEventListener("click", function () {
    openPostEditor(postId, card.dataset.caption || caption, card.dataset.location || location);
  });
  actions.appendChild(edit);

  var remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "Delete";
  remove.setAttribute("aria-label", "Delete post");
  remove.addEventListener("click", async function () {
    if (!window.confirm("Delete this post? This cannot be undone.")) return;
    remove.disabled = true;
    try {
      await api("/api/posts/" + postId, null, "DELETE");
      window.location.reload();
    } catch (error) {
      alert(error.message);
    } finally {
      remove.disabled = false;
    }
  });
  actions.appendChild(remove);
  footer.appendChild(actions);
}

document.querySelectorAll('.post-card[data-post-owner="true"]').forEach(function (card) {
  addPostOwnerActions(card, card.dataset.postId, card.dataset.caption, card.dataset.location);
});

var profilePostModal = document.querySelector('[data-modal="profile-post-modal"]');
var activeProfilePostId = null;
var activeProfilePostButton = null;
var profilePostButtons = Array.from(document.querySelectorAll("[data-profile-post]"));
var profilePostFeed = document.querySelector("#profile-post-feed");
var profileViewerSubtitle = document.querySelector("#profile-viewer-subtitle");
var profilePostCommentList = document.querySelector("#profile-post-comment-list");
var profilePostCommentLoading = document.querySelector("#profile-post-comment-loading");
var profileCommentSheet = document.querySelector("#profile-post-comment-sheet");
var profileCommentSheetCount = document.querySelector("#profile-post-sheet-count");

function setProfileCommentSheetOpen(isOpen) {
  profileCommentSheet.dataset.open = String(isOpen);
  profileCommentSheet.setAttribute("aria-hidden", String(!isOpen));
  profileCommentSheet.toggleAttribute("inert", !isOpen);
}

function closeProfileCommentSheet() {
  if (profilePostCommentForm) profilePostCommentForm.querySelector('input[name="text"]').blur();
  setProfileCommentSheetOpen(false);
}

function showCommentFormError(form, message) {
  var error = form.querySelector(".profile-comment-error");
  if (error) {
    error.textContent = message;
    error.hidden = !message;
  }
}

async function submitProfileComment(form, postId, parentId) {
  var input = form.querySelector('input[name="text"]');
  var button = form.querySelector('button[type="submit"]');
  var text = input.value.trim();
  if (!text) return;
  button.disabled = true;
  showCommentFormError(form, "");
  try {
    var data = {text: text};
    if (parentId) data.parent_id = parentId;
    await api("/api/posts/" + postId + "/comments", data);
    input.value = "";
    if (parentId) form.hidden = true;
    await loadProfileComments(postId);
  } catch (error) {
    showCommentFormError(form, error.message);
  } finally {
    button.disabled = false;
  }
}

function createProfileComment(comment, postId, allowReply) {
  var article = document.createElement("article");
  article.className = "profile-comment";

  var header = document.createElement("header");
  var avatar = document.createElement("img");
  avatar.src = comment.author_avatar;
  avatar.alt = "";
  var author = document.createElement("div");
  author.className = "profile-comment-author";
  var name = document.createElement("strong");
  name.textContent = comment.author;
  if (comment.author_verified) {
    var verified = document.createElement("span");
    verified.className = "verified";
    verified.setAttribute("aria-label", "Verified account");
    verified.textContent = "✓";
    name.appendChild(verified);
  }
  var username = document.createElement("small");
  username.textContent = "@" + comment.author_username + " · " + comment.created_at;
  author.appendChild(name);
  author.appendChild(username);
  header.appendChild(avatar);
  header.appendChild(author);
  article.appendChild(header);

  var text = document.createElement("p");
  text.textContent = comment.text;
  article.appendChild(text);

  var actions = document.createElement("div");
  actions.className = "profile-comment-actions";
  var like = document.createElement("button");
  like.type = "button";
  like.className = "profile-comment-like" + (comment.liked ? " liked" : "");
  like.setAttribute("aria-pressed", String(comment.liked));
  like.setAttribute("aria-label", comment.liked ? "Unlike comment" : "Like comment");
  var likeIcon = document.createElement("span");
  likeIcon.textContent = comment.liked ? "♥" : "♡";
  var likeCount = document.createElement("span");
  likeCount.textContent = comment.likes;
  like.appendChild(likeIcon);
  like.appendChild(likeCount);
  like.addEventListener("click", async function () {
    like.disabled = true;
    try {
      var result = await api("/api/posts/" + postId + "/comments/" + comment.id + "/like");
      like.classList.toggle("liked", result.liked);
      like.setAttribute("aria-pressed", String(result.liked));
      like.setAttribute("aria-label", result.liked ? "Unlike comment" : "Like comment");
      likeIcon.textContent = result.liked ? "♥" : "♡";
      likeCount.textContent = result.count;
    } catch (error) {
      like.title = error.message;
    } finally {
      like.disabled = false;
    }
  });
  actions.appendChild(like);

  var replyForm = document.createElement("form");
  replyForm.className = "profile-comment-composer profile-comment-reply-form";
  replyForm.hidden = true;
  var replyInput = document.createElement("input");
  replyInput.name = "text";
  replyInput.maxLength = 500;
  replyInput.placeholder = "Write a reply…";
  replyInput.required = true;
  var replySubmit = document.createElement("button");
  replySubmit.type = "submit";
  replySubmit.textContent = "Reply";
  var replyError = document.createElement("span");
  replyError.className = "profile-comment-error";
  replyError.hidden = true;
  replyForm.appendChild(replyInput);
  replyForm.appendChild(replySubmit);
  replyForm.appendChild(replyError);
  replyForm.addEventListener("submit", function (event) {
    event.preventDefault();
    submitProfileComment(replyForm, postId, comment.id);
  });

  if (allowReply) {
    var replyButton = document.createElement("button");
    replyButton.type = "button";
    replyButton.className = "profile-comment-reply-toggle";
    replyButton.textContent = "Reply";
    replyButton.addEventListener("click", function () {
      replyForm.hidden = !replyForm.hidden;
      if (!replyForm.hidden) replyInput.focus();
    });
    actions.appendChild(replyButton);
  }
  article.appendChild(actions);
  article.appendChild(replyForm);

  var replies = document.createElement("div");
  replies.className = "profile-comment-replies";
  (comment.replies || []).forEach(function (reply) {
    replies.appendChild(createProfileComment(reply, postId, false));
  });
  if (replies.childElementCount) article.appendChild(replies);
  return article;
}

async function loadProfileComments(postId) {
  profilePostCommentList.replaceChildren();
  profilePostCommentLoading.textContent = "Loading comments…";
  profilePostCommentLoading.hidden = false;
  try {
    var result = await api("/api/posts/" + postId + "/comments", null, "GET");
    if (String(postId) !== String(activeProfilePostId)) return;
    result.comments.forEach(function (comment) {
      profilePostCommentList.appendChild(createProfileComment(comment, postId, true));
    });
    profileCommentSheetCount.textContent = result.count
      ? result.count + (result.count === 1 ? " comment" : " comments")
      : "Be the first to comment";
    if (activeProfilePostButton) {
      activeProfilePostButton.dataset.comments = result.count;
      var count = activeProfilePostButton.querySelector("[data-profile-comment-count]");
      if (count) {
        count.textContent = result.count;
        count.closest("button").setAttribute("aria-label", "View " + result.count + " comments");
      }
    }
    profilePostCommentLoading.hidden = true;
    if (!result.count) {
      var empty = document.createElement("p");
      empty.className = "profile-comments-empty";
      empty.textContent = "No comments yet. Start the conversation.";
      profilePostCommentList.appendChild(empty);
    }
  } catch (error) {
    if (String(postId) === String(activeProfilePostId)) {
      profilePostCommentLoading.textContent = error.message;
      profilePostCommentLoading.hidden = false;
    }
  }
}

function openProfileCommentsForPost(card) {
  activeProfilePostId = card.dataset.postId;
  activeProfilePostButton = card;
  var count = Number(card.dataset.comments || 0);
  profileCommentSheetCount.textContent = count === 1 ? "1 comment" : count + " comments";
  profilePostCommentForm.reset();
  showCommentFormError(profilePostCommentForm, "");
  setProfileCommentSheetOpen(true);
  loadProfileComments(activeProfilePostId);
  requestAnimationFrame(function () {
    profilePostCommentForm.querySelector('input[name="text"]').focus();
  });
}

function createProfileFeedPost(button) {
  var postId = button.dataset.postId;
  var card = document.createElement("article");
  card.className = "post-card profile-feed-card";
  card.id = "profile-feed-post-" + postId;
  card.dataset.postId = postId;
  card.dataset.comments = button.dataset.comments || "0";
  card.dataset.postOwner = button.dataset.canManage || "false";
  card.dataset.caption = button.dataset.caption || "";
  card.dataset.location = button.dataset.location || "";

  var header = document.createElement("header");
  var authorLink = document.createElement("a");
  authorLink.href = "/u/" + encodeURIComponent(button.dataset.username);
  var avatar = document.createElement("img");
  avatar.src = button.dataset.avatar;
  avatar.alt = "";
  authorLink.appendChild(avatar);
  header.appendChild(authorLink);

  var authorInfo = document.createElement("div");
  var authorName = document.createElement("strong");
  authorName.textContent = button.dataset.author;
  if (button.dataset.verified === "true") {
    var verified = document.createElement("span");
    verified.className = "verified";
    verified.setAttribute("aria-label", "Verified account");
    verified.textContent = "✓";
    authorName.appendChild(verified);
  }
  var authorMeta = document.createElement("small");
  authorMeta.textContent = "@" + button.dataset.username + " · " + button.dataset.created;
  authorInfo.appendChild(authorName);
  authorInfo.appendChild(authorMeta);
  header.appendChild(authorInfo);
  card.appendChild(header);

  var image = document.createElement("img");
  image.className = "post-image";
  image.src = button.dataset.image;
  image.alt = "Photo posted by " + button.dataset.author;
  image.loading = "lazy";
  card.appendChild(image);

  var caption = button.dataset.caption || "";
  if (caption) {
    var captionText = document.createElement("p");
    captionText.textContent = caption;
    card.appendChild(captionText);
  }

  var hashtags = document.createElement("div");
  hashtags.className = "post-hashtags";
  (caption.match(/(?<!\w)#[\w]{1,50}/gu) || []).forEach(function (tag) {
    var chip = document.createElement("span");
    chip.textContent = tag;
    hashtags.appendChild(chip);
  });
  if (hashtags.childElementCount) card.appendChild(hashtags);

  if (button.dataset.location) {
    var location = document.createElement("small");
    location.className = "post-location";
    location.textContent = "⌖ " + button.dataset.location;
    card.appendChild(location);
  }

  var footer = document.createElement("footer");
  var like = document.createElement("button");
  like.type = "button";
  like.className = "like-button" + (button.dataset.liked === "true" ? " liked" : "");
  like.dataset.likePost = postId;
  like.setAttribute("aria-pressed", button.dataset.liked === "true");
  like.appendChild(document.createTextNode(button.dataset.liked === "true" ? "♥ " : "♡ "));
  var likeCount = document.createElement("span");
  likeCount.textContent = button.dataset.likes || "0";
  like.appendChild(likeCount);
  like.addEventListener("click", async function () {
    like.disabled = true;
    try {
      var result = await api("/api/posts/" + postId + "/like");
      like.classList.toggle("liked", result.liked);
      like.setAttribute("aria-pressed", String(result.liked));
      like.firstChild.textContent = result.liked ? "♥ " : "♡ ";
      likeCount.textContent = result.count;
      button.dataset.liked = String(result.liked);
      button.dataset.likes = result.count;
    } catch (error) {
      like.title = error.message;
    } finally {
      like.disabled = false;
    }
  });
  footer.appendChild(like);

  var comments = document.createElement("button");
  comments.type = "button";
  comments.setAttribute("aria-label", "View " + (button.dataset.comments || "0") + " comments");
  comments.appendChild(document.createTextNode("◯ "));
  var commentCount = document.createElement("span");
  commentCount.dataset.profileCommentCount = "";
  commentCount.textContent = button.dataset.comments || "0";
  comments.appendChild(commentCount);
  comments.addEventListener("click", function () {
    openProfileCommentsForPost(card);
  });
  footer.appendChild(comments);

  var share = document.createElement("button");
  share.type = "button";
  share.title = "Share post";
  share.setAttribute("aria-label", "Share post");
  share.textContent = "↗";
  share.addEventListener("click", async function () {
    var url = window.location.origin + "/u/" + encodeURIComponent(button.dataset.username) + "#post-" + postId;
    try {
      if (navigator.share) {
        await navigator.share({title: "TUA post", url: url});
      } else if (navigator.clipboard) {
        await navigator.clipboard.writeText(url);
        share.textContent = "✓";
        window.setTimeout(function () { share.textContent = "↗"; }, 1500);
      } else {
        share.title = "Sharing isn't available in this browser.";
      }
    } catch (error) {
      if (error.name !== "AbortError") share.title = error.message;
    }
  });
  footer.appendChild(share);

  var save = document.createElement("button");
  save.type = "button";
  save.className = "save";
  save.dataset.savePost = postId;
  save.title = "Save post";
  save.setAttribute("aria-label", "Save post");
  save.textContent = "⌑";
  save.addEventListener("click", async function () {
    save.disabled = true;
    try {
      var result = await api("/api/posts/" + postId + "/save");
      save.classList.toggle("saved", result.saved);
      save.textContent = result.saved ? "✓" : "⌑";
      save.title = result.saved ? "Unsave post" : "Save post";
    } catch (error) {
      save.title = error.message;
    } finally {
      save.disabled = false;
    }
  });
  footer.appendChild(save);
  card.appendChild(footer);
  if (button.dataset.canManage === "true") {
    addPostOwnerActions(card, postId, button.dataset.caption, button.dataset.location);
  }
  return card;
}

function openProfilePost(button) {
  closeProfileCommentSheet();
  profilePostFeed.replaceChildren();
  var sourcePosts = profilePostButtons.indexOf(button) === -1 ? [button] : profilePostButtons;
  var selectedCard = null;
  sourcePosts.forEach(function (postButton) {
    var card = createProfileFeedPost(postButton);
    profilePostFeed.appendChild(card);
    if (postButton.dataset.postId === button.dataset.postId) selectedCard = card;
  });

  document.querySelector("#profile-post-avatar").src = button.dataset.avatar;
  document.querySelector("#profile-post-avatar").alt = button.dataset.author;
  document.querySelector("#profile-post-author").textContent = button.dataset.author;
  document.querySelector("#profile-post-username").textContent = "@" + button.dataset.username;
  document.querySelector("#profile-post-verified").hidden = button.dataset.verified !== "true";
  profileViewerSubtitle.textContent = "Posts from @" + button.dataset.username;
  profilePostModal.hidden = false;
  syncModalState();

  requestAnimationFrame(function () {
    if (selectedCard) selectedCard.scrollIntoView({block: "start", behavior: "smooth"});
  });
}

document.querySelectorAll("[data-profile-post]").forEach(function (button) {
  button.addEventListener("click", function () {
    openProfilePost(button);
  });
});
document.querySelectorAll("[data-open-post-comments]").forEach(function (button) {
  button.addEventListener("click", function () {
    openProfileCommentsForPost(button);
  });
});

var profileCommentSheetHandle = document.querySelector("[data-sheet-handle]");
var sheetDragStartY = null;
function finishProfileCommentSheetDrag(event) {
  if (sheetDragStartY === null) return;
  var distance = Math.max(0, event.clientY - sheetDragStartY);
  sheetDragStartY = null;
  profileCommentSheet.style.transition = "";
  profileCommentSheet.style.removeProperty("--sheet-drag-offset");
  if (distance > 80) closeProfileCommentSheet();
}
if (profileCommentSheetHandle) {
  profileCommentSheetHandle.addEventListener("pointerdown", function (event) {
    sheetDragStartY = event.clientY;
    profileCommentSheetHandle.setPointerCapture(event.pointerId);
    profileCommentSheet.style.transition = "none";
  });
  profileCommentSheetHandle.addEventListener("pointermove", function (event) {
    if (sheetDragStartY === null) return;
    var distance = Math.max(0, event.clientY - sheetDragStartY);
    profileCommentSheet.style.setProperty("--sheet-drag-offset", distance + "px");
  });
  profileCommentSheetHandle.addEventListener("pointerup", finishProfileCommentSheetDrag);
  profileCommentSheetHandle.addEventListener("pointercancel", finishProfileCommentSheetDrag);
}

var profilePostCommentForm = document.querySelector("#profile-post-comment-form");
if (profilePostCommentForm) {
  profilePostCommentForm.addEventListener("submit", function (event) {
    event.preventDefault();
    if (activeProfilePostId) submitProfileComment(profilePostCommentForm, activeProfilePostId, null);
  });
}
var sharedProfilePostMatch = window.location.hash.match(/^#post-(\d+)$/);
if (sharedProfilePostMatch) {
  var sharedProfilePost = profilePostButtons.find(function (button) {
    return button.dataset.postId === sharedProfilePostMatch[1];
  });
  if (sharedProfilePost) openProfilePost(sharedProfilePost);
}

var noteForm = document.querySelector("#note-form");
if (noteForm) {
  var noteInput = noteForm.querySelector('textarea[name="text"]');
  var noteCount = document.querySelector("#note-character-count");
  var noteError = document.querySelector("#note-error");
  var noteSubmit = noteForm.querySelector('button[type="submit"]');

  function updateNoteCount() {
    noteCount.textContent = noteInput.value.length + "/60";
  }

  noteInput.addEventListener("input", updateNoteCount);
  updateNoteCount();
  noteForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    noteSubmit.disabled = true;
    noteError.hidden = true;
    try {
      await api("/api/notes", {text: noteInput.value});
      window.location.reload();
    } catch (error) {
      noteError.textContent = error.message;
      noteError.hidden = false;
      noteSubmit.disabled = false;
    }
  });
}

document.querySelectorAll("[data-delete-note]").forEach(function (button) {
  button.addEventListener("click", async function () {
    button.disabled = true;
    try {
      await api("/api/notes", null, "DELETE");
      window.location.reload();
    } catch (error) {
      button.disabled = false;
      var noteError = document.querySelector("#note-error");
      if (noteError) {
        noteError.textContent = error.message;
        noteError.hidden = false;
      }
    }
  });
});

if (postForm) {
  postImageInput.addEventListener("change", function () {
    selectPostPhoto(postImageInput.files && postImageInput.files[0]);
  });
  postCaption.addEventListener("input", function () {
    postCaptionCount.textContent = postCaption.value.length.toLocaleString() + "/2,200";
  });
  postMediaPanel.addEventListener("dragover", function (event) {
    event.preventDefault();
    postMediaPanel.classList.add("is-dragging");
  });
  postMediaPanel.addEventListener("dragleave", function (event) {
    if (!postMediaPanel.contains(event.relatedTarget)) postMediaPanel.classList.remove("is-dragging");
  });
  postMediaPanel.addEventListener("drop", function (event) {
    event.preventDefault();
    postMediaPanel.classList.remove("is-dragging");
    var file = event.dataTransfer.files[0];
    if (!file) return;
    var transfer = new DataTransfer();
    transfer.items.add(file);
    postImageInput.files = transfer.files;
    selectPostPhoto(file);
  });
  postForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!postImageInput.files || !postImageInput.files.length) {
      showPostError("Choose a photo before publishing.");
      return;
    }
    postPublishButton.disabled = true;
    postPublishButton.textContent = "Posting…";
    postForm.classList.add("is-uploading");
    showPostError("");
    try {
      var response = await fetch("/api/posts", {method: "POST", body: new FormData(postForm)});
      var result = await response.json().catch(function () { return {}; });
      if (!response.ok) {
        throw new Error(response.status === 413
          ? "That photo is too large to upload. Choose one under 25 MB."
          : result.error || "Could not publish the photo. Please try again.");
      }
      window.location.assign("/home#post-" + result.id);
    } catch (error) {
      showPostError(error.message);
      postForm.classList.remove("is-uploading");
      postPublishButton.disabled = false;
      postPublishButton.textContent = "Post";
    }
  });
}

var chatImageInput = document.querySelector("#chat-image");
if (chatImageInput) {
  chatImageInput.addEventListener("change", function () {
    var fileName = document.querySelector("#chat-image-name");
    if (fileName) fileName.textContent = chatImageInput.files && chatImageInput.files[0] ? chatImageInput.files[0].name : "";
  });
}

document.querySelectorAll("[data-like-post]").forEach(function (button) {
  button.addEventListener("click", async function () {
    try {
      var result = await api("/api/posts/" + button.dataset.likePost + "/like");
      button.classList.toggle("liked", result.liked);
      button.querySelector("span").textContent = result.count;
      button.setAttribute("aria-pressed", String(result.liked));
      button.setAttribute("aria-label", result.liked ? "Unlike post" : "Like post");
      button.title = result.liked ? "Unlike post" : "Like post";
    } catch (error) {
      alert(error.message);
    }
  });
});

document.querySelectorAll("[data-save-post]").forEach(function (button) {
  button.addEventListener("click", async function () {
    try {
      var result = await api("/api/posts/" + button.dataset.savePost + "/save");
      button.classList.toggle("saved", result.saved);
      button.setAttribute("aria-pressed", String(result.saved));
      button.setAttribute("aria-label", result.saved ? "Remove saved post" : "Save post");
      button.title = result.saved ? "Remove saved post" : "Save post";
    } catch (error) {
      alert(error.message);
    }
  });
});

document.querySelectorAll("[data-share-post]").forEach(function (button) {
  button.addEventListener("click", async function () {
    var url = window.location.origin + "/home#post-" + button.dataset.sharePost;
    try {
      if (navigator.share) {
        await navigator.share({title: "TUA post", url: url});
      } else if (navigator.clipboard) {
        await navigator.clipboard.writeText(url);
        button.classList.add("copied");
        button.setAttribute("aria-label", "Link copied");
        button.title = "Link copied";
        setTimeout(function () {
          button.classList.remove("copied");
          button.setAttribute("aria-label", "Share post");
          button.title = "Share post";
        }, 1500);
      }
    } catch (error) {
      // Sharing cancelled or unavailable.
    }
  });
});

var markReadButton = document.querySelector("[data-mark-read]");
if (markReadButton) {
  markReadButton.addEventListener("click", async function () {
    try {
      await api("/api/notifications/read");
      document.querySelectorAll(".notification-row").forEach(function (row) { row.classList.remove("unread"); });
      document.querySelectorAll(".unread-dot").forEach(function (dot) { dot.remove(); });
      markReadButton.textContent = "All caught up";
    } catch (error) {
      alert(error.message);
    }
  });
}

document.querySelectorAll(".filter-row").forEach(function (filterRow) {
  filterRow.querySelectorAll("button").forEach(function (button) {
    button.addEventListener("click", function () {
      filterRow.querySelectorAll("button").forEach(function (item) { item.classList.remove("active"); });
      button.classList.add("active");
    });
  });
});

document.querySelectorAll(".detail-tabs").forEach(function (tabs) {
  tabs.querySelectorAll("button").forEach(function (button) {
    button.addEventListener("click", function () {
      tabs.querySelectorAll("button").forEach(function (item) { item.classList.remove("active"); });
      button.classList.add("active");
    });
  });
});

document.querySelectorAll("[data-follow-user]").forEach(function (button) {
  button.addEventListener("click", async function () {
    button.disabled = true;
    try {
      var result = await api("/api/users/" + button.dataset.followUser + "/follow");
      button.textContent = result.following ? "Following" : "Follow";
      button.setAttribute("aria-pressed", String(result.following));
      button.classList.toggle("primary-button", !result.following);
      button.classList.toggle("secondary-button", result.following);
      document.querySelectorAll("[data-profile-follower-count]").forEach(function (count) {
        count.textContent = result.followers;
      });
    } catch (error) {
      alert(error.message);
    } finally {
      button.disabled = false;
    }
  });
});

var eventForm = document.querySelector("#create-event-form");
var eventCoverInput = document.querySelector("#event-cover");
var eventCoverPreview = document.querySelector("#event-cover-preview");
var eventCoverPreviewUrl = null;
var eventFormError = document.querySelector("#event-form-error");

function clearEventCoverPreview() {
  if (eventCoverPreviewUrl) URL.revokeObjectURL(eventCoverPreviewUrl);
  eventCoverPreviewUrl = null;
  if (eventCoverPreview) {
    eventCoverPreview.removeAttribute("src");
    eventCoverPreview.hidden = true;
  }
}

if (eventCoverInput) {
  eventCoverInput.addEventListener("change", function () {
    var file = eventCoverInput.files[0];
    if (!file) {
      clearEventCoverPreview();
      return;
    }
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 25 * 1024 * 1024) {
      eventCoverInput.value = "";
      clearEventCoverPreview();
      eventFormError.textContent = file.size > 25 * 1024 * 1024
        ? "Choose an event photo smaller than 25 MB."
        : "Choose a JPG, PNG, or WebP event photo.";
      eventFormError.hidden = false;
      return;
    }
    eventFormError.hidden = true;
    clearEventCoverPreview();
    eventCoverPreviewUrl = URL.createObjectURL(file);
    eventCoverPreview.src = eventCoverPreviewUrl;
    eventCoverPreview.hidden = false;
  });
}

if (eventForm) {
  eventForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    var submit = eventForm.querySelector('button[type="submit"]');
    submit.disabled = true;
    eventFormError.hidden = true;
    try {
      var result = await api("/api/events", new FormData(eventForm));
      window.location.href = "/events/" + result.id;
    } catch (error) {
      eventFormError.textContent = error.message;
      eventFormError.hidden = false;
      submit.disabled = false;
    }
  });
}

var editEventForm = document.querySelector("#edit-event-form");
var editEventImageInput = document.querySelector("#edit-event-cover");
var editEventImagePreview = document.querySelector("#edit-event-cover-preview");
var editEventRemoveImage = editEventForm && editEventForm.querySelector('input[name="remove_image"]');
var editEventFormError = document.querySelector("#edit-event-form-error");
var editEventPreviewUrl = null;

function resetEditEventPhotoPreview() {
  if (editEventPreviewUrl) URL.revokeObjectURL(editEventPreviewUrl);
  editEventPreviewUrl = null;
  if (editEventImageInput) editEventImageInput.value = "";
  if (editEventImagePreview) {
    editEventImagePreview.src = editEventImagePreview.dataset.original;
    editEventImagePreview.hidden = false;
  }
}

if (editEventImageInput) {
  editEventImageInput.addEventListener("change", function () {
    var file = editEventImageInput.files[0];
    if (!file) {
      resetEditEventPhotoPreview();
      return;
    }
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 25 * 1024 * 1024) {
      editEventImageInput.value = "";
      resetEditEventPhotoPreview();
      editEventFormError.textContent = file.size > 25 * 1024 * 1024
        ? "Choose an event photo smaller than 25 MB."
        : "Choose a JPG, PNG, or WebP event photo.";
      editEventFormError.hidden = false;
      return;
    }
    editEventRemoveImage.checked = false;
    editEventFormError.hidden = true;
    if (editEventPreviewUrl) URL.revokeObjectURL(editEventPreviewUrl);
    editEventPreviewUrl = URL.createObjectURL(file);
    editEventImagePreview.src = editEventPreviewUrl;
    editEventImagePreview.hidden = false;
  });
}

if (editEventRemoveImage) {
  editEventRemoveImage.addEventListener("change", function () {
    if (editEventRemoveImage.checked) {
      if (editEventPreviewUrl) URL.revokeObjectURL(editEventPreviewUrl);
      editEventPreviewUrl = null;
      editEventImageInput.value = "";
      editEventImagePreview.hidden = true;
    } else {
      resetEditEventPhotoPreview();
    }
  });
}

if (editEventForm) {
  editEventForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    var submit = editEventForm.querySelector('button[type="submit"]');
    submit.disabled = true;
    editEventFormError.hidden = true;
    try {
      await api("/api/events/" + editEventForm.dataset.eventId, new FormData(editEventForm), "PATCH");
      window.location.reload();
    } catch (error) {
      editEventFormError.textContent = error.message;
      editEventFormError.hidden = false;
      submit.disabled = false;
    }
  });
}

document.querySelectorAll("[data-event-status]").forEach(function (button) {
  button.addEventListener("click", async function () {
    var eventId = button.closest("[data-event-id]").dataset.eventId;
    try {
      var result = await api("/api/events/" + eventId + "/attendance", {status: button.dataset.eventStatus});
      button.textContent = result.status === "pending" ? "Request pending"
        : result.status === "approved" || result.status === "attending" ? "You're attending"
        : "Request to attend";
      button.disabled = true;
    } catch (error) {
      alert(error.message);
    }
  });
});

document.querySelectorAll("[data-manage-attendance]").forEach(function (button) {
  button.addEventListener("click", async function () {
    var eventId = button.dataset.eventId;
    var userId = button.dataset.userId;
    var status = button.dataset.manageAttendance;
    button.disabled = true;
    try {
      await api("/api/events/" + eventId + "/attendance/" + userId, {status: status});
      window.location.reload();
    } catch (error) {
      alert(error.message);
      button.disabled = false;
    }
  });
});

document.querySelectorAll("[data-start-chat]").forEach(function (button) {
  button.addEventListener("click", async function () {
    try {
      var result = await api("/api/messages/start/" + button.dataset.startChat);
      window.location.href = "/messages/" + result.id;
    } catch (error) {
      alert(error.message);
    }
  });
});

document.querySelectorAll("[data-discover-action]").forEach(function (button) {
  button.addEventListener("click", async function () {
    var stage = document.querySelector("#swipe-stage");
    var card = stage && stage.querySelector(".profile-card:not([hidden])");
    if (!card) return;
    var next = card.nextElementSibling;
    try {
      var result = await api("/api/discover/" + card.dataset.personId, {action: button.dataset.discoverAction});
      card.hidden = true;
      if (next && next.classList.contains("profile-card")) next.hidden = false;
      if (result.matched) alert("It is a match!");
    } catch (error) {
      alert(error.message);
    }
  });
});

setTimeout(function () {
  document.querySelectorAll(".flash").forEach(function (flash) {
    flash.remove();
  });
}, 4500);

var conversationSearch = document.querySelector("#conversation-search");
if (conversationSearch) {
  conversationSearch.addEventListener("input", function () {
    var query = conversationSearch.value.trim().toLowerCase();
    document.querySelectorAll("[data-conversation-name]").forEach(function (row) {
      var name = (row.dataset.conversationName || "").toLowerCase();
      row.hidden = !name.includes(query);
    });
  });
}

document.querySelectorAll("[data-confirm-delete-chat]").forEach(function (form) {
  form.addEventListener("submit", function (event) {
    if (!window.confirm("Remove this chat from your inbox? Other participants will keep their chat history.")) {
      event.preventDefault();
    }
  });
});

document.querySelectorAll("[data-focus-message-search]").forEach(function (button) {
  button.addEventListener("click", function () {
    if (conversationSearch) {
      conversationSearch.focus();
      conversationSearch.scrollIntoView({block: "center"});
    }
  });
});

var chatPanel = document.querySelector(".chat-panel[data-conversation-id]");
if (chatPanel) {
  var conversationId = chatPanel.dataset.conversationId;
  var currentUserId = chatPanel.dataset.currentUserId;
  var chatMessages = document.querySelector("#chat-messages");
  var chatForm = chatPanel.querySelector(".chat-composer");
  var chatInput = chatForm.querySelector('input[name="text"]');
  var chatImageInput = chatForm.querySelector('input[name="image"]');
  var chatImagePreview = document.querySelector("#chat-image-preview");
  var chatImagePreviewImage = document.querySelector("#chat-image-preview-image");
  var chatImageName = document.querySelector("#chat-image-name");
  var chatImageRemove = document.querySelector("#chat-image-remove");
  var chatVoiceToggle = document.querySelector("#chat-voice-toggle");
  var chatRecordingStatus = document.querySelector("#chat-recording-status");
  var chatAudioPreview = document.querySelector("#chat-audio-preview");
  var chatAudioPlayer = document.querySelector("#chat-audio-preview-player");
  var chatAudioRemove = document.querySelector("#chat-audio-remove");
  var chatSendError = document.querySelector("#chat-send-error");
  var chatSendButton = chatForm.querySelector('button[type="submit"]');
  var typingIndicator = document.querySelector("#typing-indicator");
  var typingTimer = null;
  var stopTimer = null;
  var socket = appSocket;
  var knownMessageIds = new Set();
  var chatMessageActions = document.querySelector("#chat-message-actions");
  var chatActionStatus = document.querySelector("[data-chat-action-status]");
  var chatPinnedBanner = document.querySelector("#chat-pinned-banner");
  var forwardDialog = document.querySelector("#chat-forward-dialog");
  var forwardForm = document.querySelector("#chat-forward-form");
  var forwardError = document.querySelector("[data-forward-error]");
  var forwardSubmit = document.querySelector("[data-forward-submit]");
  var activeMessageItem = null;
  var activeMessageTrigger = null;
  var forwardMessageId = null;
  var chatActionStatusTimer = null;

  chatMessages.querySelectorAll(".chat-message[data-message-id]").forEach(function (message) {
    knownMessageIds.add(message.dataset.messageId);
  });

  if (chatMessageActions) document.body.appendChild(chatMessageActions);

  function showChatActionStatus(message) {
    chatActionStatus.textContent = message;
    chatActionStatus.hidden = !message;
    clearTimeout(chatActionStatusTimer);
    if (message) {
      chatActionStatusTimer = setTimeout(function () {
        chatActionStatus.hidden = true;
      }, 3200);
    }
  }

  function closeChatMessageActions(restoreFocus) {
    if (!chatMessageActions || chatMessageActions.hidden) return;
    chatMessageActions.hidden = true;
    if (activeMessageTrigger) activeMessageTrigger.setAttribute("aria-expanded", "false");
    if (restoreFocus && activeMessageTrigger) activeMessageTrigger.focus();
    activeMessageItem = null;
    activeMessageTrigger = null;
  }

  function updateChatMessageMenu(item, trigger) {
    var outgoing = item.dataset.senderId === String(currentUserId);
    var deleted = item.dataset.deleted === "true";
    var text = item.querySelector(".chat-message-text");
    var createdAt = Date.parse(item.dataset.createdAt || "");
    var canEdit = outgoing && !deleted && !!text &&
      item.dataset.canEdit === "true" &&
      (!Number.isFinite(createdAt) || Date.now() - createdAt < 30 * 60 * 1000);
    chatMessageActions.querySelector('[data-message-action="edit"]').hidden = !canEdit;
    chatMessageActions.querySelector('[data-message-action="delete-me"]').hidden = false;
    chatMessageActions.querySelector('[data-message-action="delete-everyone"]').hidden = !outgoing || deleted;
    chatMessageActions.querySelector('[data-message-action="forward"]').hidden = deleted;
    chatMessageActions.querySelector('[data-message-action="star"]').hidden = deleted;
    chatMessageActions.querySelector('[data-message-action="pin"]').hidden = deleted;
    chatMessageActions.querySelector('[data-message-action="copy"]').hidden = deleted || !text;
    chatMessageActions.querySelector('[data-message-action="star"] span').textContent =
      item.querySelector("[data-message-star]").hidden ? "Star" : "Unstar";
    chatMessageActions.querySelector('[data-message-action="pin"] span').textContent =
      item.querySelector("[data-message-pin]").hidden ? "Pin" : "Unpin";
    if (trigger) trigger.setAttribute("aria-expanded", "true");
  }

  function openChatMessageActions(trigger, item) {
    if (activeMessageTrigger === trigger && !chatMessageActions.hidden) {
      closeChatMessageActions(false);
      return;
    }
    closeChatMessageActions(false);
    activeMessageItem = item;
    activeMessageTrigger = trigger;
    updateChatMessageMenu(item, trigger);
    chatMessageActions.hidden = false;
    var triggerRect = trigger.getBoundingClientRect();
    var menuRect = chatMessageActions.getBoundingClientRect();
    var left = Math.max(12, Math.min(triggerRect.right - menuRect.width, window.innerWidth - menuRect.width - 12));
    var top = triggerRect.bottom + 8;
    if (top + menuRect.height > window.innerHeight - 12) {
      top = Math.max(12, triggerRect.top - menuRect.height - 8);
    }
    chatMessageActions.style.left = left + "px";
    chatMessageActions.style.top = top + "px";
    chatMessageActions.querySelector('[role="menuitem"]:not([hidden])').focus();
  }

  function setMessageStarIndicator(item, starred) {
    var indicator = item.querySelector("[data-message-star]");
    indicator.hidden = !starred;
    if (activeMessageItem === item && !chatMessageActions.hidden) {
      updateChatMessageMenu(item, activeMessageTrigger);
    }
  }

  function setMessagePinIndicator(item, pinned) {
    var indicator = item.querySelector("[data-message-pin]");
    indicator.hidden = !pinned;
    updatePinnedMessageBanner();
    if (activeMessageItem === item && !chatMessageActions.hidden) {
      updateChatMessageMenu(item, activeMessageTrigger);
    }
  }

  function updatePinnedMessageBanner() {
    if (!chatPinnedBanner) return;
    var pinnedMessages = Array.from(chatMessages.querySelectorAll(".chat-message")).filter(function (item) {
      var indicator = item.querySelector("[data-message-pin]");
      return item.dataset.deleted !== "true" && indicator && !indicator.hidden;
    });
    if (!pinnedMessages.length) {
      chatPinnedBanner.hidden = true;
      chatPinnedBanner.dataset.pinnedMessageId = "";
      return;
    }
    var latest = pinnedMessages[pinnedMessages.length - 1];
    var preview = latest.querySelector(".chat-message-text");
    if (!preview) preview = latest.querySelector(".message-image,.message-audio");
    var previewText = preview && preview.tagName === "IMG" ? "Photo"
      : preview && preview.tagName === "AUDIO" ? "Voice message"
        : preview ? preview.textContent.trim() : "Message";
    chatPinnedBanner.hidden = false;
    chatPinnedBanner.dataset.pinnedMessageId = latest.dataset.messageId;
    chatPinnedBanner.querySelector("[data-pinned-label]").textContent =
      pinnedMessages.length > 1 ? "Pinned messages · " + pinnedMessages.length : "Pinned message";
    chatPinnedBanner.querySelector("[data-pinned-preview]").textContent = previewText;
  }

  updatePinnedMessageBanner();

  function applyMessageUpdate(update) {
    var item = chatMessages.querySelector('[data-message-id="' + update.id + '"]');
    if (!item) return;
    if (update.deleted_at) {
      item.dataset.deleted = "true";
      item.dataset.canEdit = "false";
      item.classList.add("is-deleted");
      item.querySelectorAll(".message-image,.message-audio,.chat-message-text,.chat-message-forwarded,.chat-message-edit-form")
        .forEach(function (content) { content.remove(); });
      var deletedText = item.querySelector(".chat-message-deleted");
      if (!deletedText) {
        deletedText = document.createElement("p");
        deletedText.className = "chat-message-deleted";
        item.querySelector(".chat-message-meta").before(deletedText);
      }
      deletedText.textContent = item.dataset.senderId === String(currentUserId)
        ? "You deleted this message"
        : "This message was deleted";
      setMessageStarIndicator(item, false);
      setMessagePinIndicator(item, false);
      var menuTrigger = item.querySelector("[data-message-menu-trigger]");
      if (menuTrigger) menuTrigger.disabled = false;
    } else if (typeof update.text === "string") {
      var editForm = item.querySelector(".chat-message-edit-form");
      if (editForm) editForm.remove();
      var paragraph = item.querySelector(".chat-message-text");
      if (!paragraph) {
        paragraph = document.createElement("p");
        paragraph.className = "chat-message-text";
        item.querySelector(".chat-message-meta").before(paragraph);
      }
      paragraph.textContent = update.text;
      item.dataset.canEdit = "true";
    }
    if (Object.prototype.hasOwnProperty.call(update, "edited_at")) {
      var edited = item.querySelector("[data-message-edited]");
      if (edited) edited.hidden = !update.edited_at;
    }
    if (Object.prototype.hasOwnProperty.call(update, "is_pinned")) {
      setMessagePinIndicator(item, update.is_pinned);
    }
    closeChatMessageActions(false);
  }

  function beginMessageEdit(item) {
    var paragraph = item.querySelector(".chat-message-text");
    if (!paragraph) return;
    var form = document.createElement("form");
    form.className = "chat-message-edit-form";
    var textarea = document.createElement("textarea");
    textarea.value = paragraph.textContent;
    textarea.setAttribute("aria-label", "Edit message");
    var controls = document.createElement("div");
    controls.className = "chat-message-edit-controls";
    var cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "secondary-button";
    cancel.textContent = "Cancel";
    var save = document.createElement("button");
    save.type = "submit";
    save.className = "primary-button";
    save.textContent = "Save";
    controls.append(cancel, save);
    form.append(textarea, controls);
    paragraph.replaceWith(form);
    textarea.focus();
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    cancel.addEventListener("click", function () {
      form.replaceWith(paragraph);
    });
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      save.disabled = true;
      try {
        var response = await api("/api/messages/" + item.dataset.messageId, {text: textarea.value}, "PATCH");
        applyMessageUpdate(response);
        showChatActionStatus("Message updated");
      } catch (error) {
        showChatActionStatus(error.message);
        save.disabled = false;
      }
    });
  }

  function closeForwardDialog() {
    if (forwardDialog.open) forwardDialog.close();
    forwardForm.reset();
    forwardSubmit.disabled = true;
    forwardError.hidden = true;
    forwardMessageId = null;
  }

  chatMessages.addEventListener("click", function (event) {
    var trigger = event.target.closest("[data-message-menu-trigger]");
    if (!trigger) return;
    var item = trigger.closest(".chat-message");
    if (item) openChatMessageActions(trigger, item);
  });

  chatPinnedBanner.addEventListener("click", function () {
    var pinned = chatMessages.querySelector(
      '[data-message-id="' + chatPinnedBanner.dataset.pinnedMessageId + '"]',
    );
    if (!pinned) return;
    pinned.scrollIntoView({behavior: "smooth", block: "center"});
    pinned.classList.add("is-pin-focused");
    setTimeout(function () { pinned.classList.remove("is-pin-focused"); }, 1500);
  });

  document.addEventListener("click", function (event) {
    if (!chatMessageActions.hidden && !chatMessageActions.contains(event.target) &&
      !event.target.closest("[data-message-menu-trigger]")) {
      closeChatMessageActions(false);
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !chatMessageActions.hidden) closeChatMessageActions(true);
  });

  chatMessageActions.addEventListener("click", async function (event) {
    var actionButton = event.target.closest("[data-message-action]");
    if (!actionButton || !activeMessageItem) return;
    var action = actionButton.dataset.messageAction;
    var item = activeMessageItem;
    var messageId = item.dataset.messageId;
    closeChatMessageActions(false);
    if (action === "edit") {
      beginMessageEdit(item);
      return;
    }
    if (action === "forward") {
      forwardMessageId = messageId;
      if (typeof forwardDialog.showModal === "function") forwardDialog.showModal();
      else forwardDialog.setAttribute("open", "");
      return;
    }
    if (action === "copy") {
      try {
        await navigator.clipboard.writeText(item.querySelector(".chat-message-text").textContent);
        showChatActionStatus("Message copied");
      } catch (error) {
        showChatActionStatus("Could not copy this message on this device.");
      }
      return;
    }
    if (action === "delete-me" || action === "delete-everyone") {
      var scope = action === "delete-everyone" ? "everyone" : "me";
      if (scope === "everyone" &&
        !window.confirm("Delete this message for everyone? This cannot be undone.")) return;
      try {
        await api("/api/messages/" + messageId, {scope: scope}, "DELETE");
        if (scope === "me") {
          item.classList.add("is-removing");
          setTimeout(function () {
            item.remove();
            updatePinnedMessageBanner();
          }, 180);
          showChatActionStatus("Message deleted for you");
        } else {
          applyMessageUpdate({id: messageId, deleted_at: new Date().toISOString()});
          showChatActionStatus("Message deleted for everyone");
        }
      } catch (error) {
        showChatActionStatus(error.message);
      }
      return;
    }
    if (action === "star") {
      var starred = item.querySelector("[data-message-star]").hidden;
      try {
        var starResponse = await api("/api/messages/" + messageId + "/star", {starred: starred}, "PUT");
        setMessageStarIndicator(item, starResponse.starred);
        showChatActionStatus(starResponse.starred ? "Message starred" : "Star removed");
      } catch (error) {
        showChatActionStatus(error.message);
      }
      return;
    }
    if (action === "pin") {
      var pinned = item.querySelector("[data-message-pin]").hidden;
      try {
        var pinResponse = await api("/api/messages/" + messageId + "/pin", {pinned: pinned}, "PUT");
        setMessagePinIndicator(item, pinResponse.is_pinned);
        showChatActionStatus(pinResponse.is_pinned ? "Message pinned in this chat" : "Message unpinned");
      } catch (error) {
        showChatActionStatus(error.message);
      }
    }
  });

  if (forwardDialog) {
    forwardDialog.querySelectorAll("[data-close-forward]").forEach(function (button) {
      button.addEventListener("click", closeForwardDialog);
    });
    forwardForm.addEventListener("change", function (event) {
      if (event.target.name === "conversation_id") forwardSubmit.disabled = false;
    });
    forwardForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      var target = new FormData(forwardForm).get("conversation_id");
      if (!target || !forwardMessageId) return;
      forwardSubmit.disabled = true;
      forwardError.hidden = true;
      try {
        await api("/api/messages/" + forwardMessageId + "/forward", {
          conversation_id: Number(target),
        });
        closeForwardDialog();
        showChatActionStatus("Message forwarded");
      } catch (error) {
        forwardError.textContent = error.message;
        forwardError.hidden = false;
        forwardSubmit.disabled = false;
      }
    });
    forwardDialog.addEventListener("close", function () {
      forwardForm.reset();
      forwardSubmit.disabled = true;
      forwardError.hidden = true;
      forwardMessageId = null;
    });
  }

  function showChatSendError(message) {
    chatSendError.textContent = message;
    chatSendError.hidden = !message;
  }

  function clearChatPhoto() {
    if (chatImagePreviewUrl) URL.revokeObjectURL(chatImagePreviewUrl);
    chatImagePreviewUrl = null;
    chatImageInput.value = "";
    chatImagePreviewImage.removeAttribute("src");
    chatImagePreview.hidden = true;
    chatImageName.textContent = "";
  }

  var chatImagePreviewUrl = null;
  chatImageInput.addEventListener("change", function () {
    var file = chatImageInput.files[0];
    if (!file) {
      clearChatPhoto();
      return;
    }
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 25 * 1024 * 1024) {
      clearChatPhoto();
      showChatSendError(file.size > 25 * 1024 * 1024
        ? "Choose a photo smaller than 25 MB."
        : "Choose a JPG, PNG, or WebP photo.");
      return;
    }
    showChatSendError("");
    if (chatImagePreviewUrl) URL.revokeObjectURL(chatImagePreviewUrl);
    chatImagePreviewUrl = URL.createObjectURL(file);
    chatImagePreviewImage.src = chatImagePreviewUrl;
    chatImagePreview.hidden = false;
    chatImageName.textContent = file.name;
  });
  chatImageRemove.addEventListener("click", clearChatPhoto);

  var voiceRecorder = null;
  var voiceStream = null;
  var voiceChunks = [];
  var voiceBlob = null;
  var voicePreviewUrl = null;
  var voiceRecordingTimer = null;
  var voiceRecordingStartedAt = 0;

  function setVoiceRecordingState(recording) {
    chatVoiceToggle.classList.toggle("is-recording", recording);
    chatVoiceToggle.setAttribute("aria-label", recording ? "Stop recording voice message" : "Record a voice message");
    chatVoiceToggle.title = recording ? "Stop recording" : "Record a voice message";
  }

  function clearVoiceMessage() {
    if (voicePreviewUrl) URL.revokeObjectURL(voicePreviewUrl);
    voicePreviewUrl = null;
    voiceBlob = null;
    chatAudioPlayer.removeAttribute("src");
    chatAudioPlayer.load();
    chatAudioPreview.hidden = true;
  }

  function stopVoiceStream() {
    if (voiceStream) {
      voiceStream.getTracks().forEach(function (track) { track.stop(); });
      voiceStream = null;
    }
    clearInterval(voiceRecordingTimer);
    voiceRecordingTimer = null;
    chatRecordingStatus.hidden = true;
    chatVoiceToggle.disabled = false;
    setVoiceRecordingState(false);
  }

  function formatVoiceDuration(seconds) {
    var minutes = Math.floor(seconds / 60);
    var remainder = String(seconds % 60).padStart(2, "0");
    return minutes + ":" + remainder;
  }

  async function startVoiceRecording() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
      showChatSendError("Voice recording is not supported in this browser.");
      return;
    }
    chatVoiceToggle.disabled = true;
    showChatSendError("");
    try {
      voiceStream = await navigator.mediaDevices.getUserMedia({audio: true});
      var preferredTypes = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
        var mimeType = typeof MediaRecorder.isTypeSupported === "function"
          ? preferredTypes.find(function (type) { return MediaRecorder.isTypeSupported(type); })
          : "";
      voiceRecorder = new MediaRecorder(voiceStream, mimeType ? {mimeType: mimeType} : undefined);
      voiceChunks = [];
      voiceRecorder.addEventListener("dataavailable", function (event) {
        if (event.data.size) voiceChunks.push(event.data);
      });
      voiceRecorder.addEventListener("stop", function () {
        stopVoiceStream();
        var recording = new Blob(voiceChunks, {type: voiceRecorder.mimeType || "audio/webm"});
        voiceChunks = [];
        if (!recording.size) {
          showChatSendError("The voice recording was empty. Please try again.");
          return;
        }
        if (recording.size > 25 * 1024 * 1024) {
          showChatSendError("Choose a voice recording smaller than 25 MB.");
          return;
        }
        clearVoiceMessage();
        voiceBlob = recording;
        voicePreviewUrl = URL.createObjectURL(recording);
        chatAudioPlayer.src = voicePreviewUrl;
        chatAudioPreview.hidden = false;
        showChatSendError("");
      });
      voiceRecorder.addEventListener("error", function () {
        stopVoiceStream();
        showChatSendError("The voice recording could not be completed. Please try again.");
      });
      voiceRecorder.start();
      voiceRecordingStartedAt = Date.now();
      setVoiceRecordingState(true);
      chatVoiceToggle.disabled = false;
      var updateRecordingStatus = function () {
        var elapsed = Math.floor((Date.now() - voiceRecordingStartedAt) / 1000);
        chatRecordingStatus.textContent = "Recording · " + formatVoiceDuration(elapsed);
        chatRecordingStatus.hidden = false;
      };
      updateRecordingStatus();
      voiceRecordingTimer = setInterval(updateRecordingStatus, 1000);
    } catch (error) {
      stopVoiceStream();
      showChatSendError(error.name === "NotAllowedError"
        ? "Allow microphone access to record a voice message."
        : "Could not access the microphone. Please try again.");
    }
  }

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
    chatVoiceToggle.disabled = true;
    chatVoiceToggle.title = "Voice recording is not supported in this browser";
  } else {
    chatVoiceToggle.addEventListener("click", function () {
      if (voiceRecorder && voiceRecorder.state === "recording") {
        chatVoiceToggle.disabled = true;
        voiceRecorder.stop();
      } else {
        startVoiceRecording();
      }
    });
  }
  chatAudioRemove.addEventListener("click", clearVoiceMessage);

  function scrollChatToBottom() {
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }

  function appendLiveMessage(message) {
    if (!message || knownMessageIds.has(String(message.id))) return null;
    knownMessageIds.add(String(message.id));
    var outgoing = String(message.sender_id) === String(currentUserId);
    var item = document.createElement("div");
    item.className = "chat-message" + (outgoing ? " outgoing" : "");
    item.dataset.messageId = message.id;
    item.dataset.senderId = message.sender_id;
    item.dataset.createdAt = message.created_at_iso || "";
    item.dataset.deleted = "false";
    item.dataset.canEdit = outgoing && message.text && message.created_at_iso ? "true" : "false";
    var heading = document.createElement("div");
    heading.className = "chat-message-heading";
    var sender = document.createElement("small");
    sender.textContent = message.sender_name;
    if (message.sender_verified) {
      var badge = document.createElement("span");
      badge.className = "verified";
      badge.setAttribute("aria-label", "Verified account");
      badge.textContent = "✓";
      sender.appendChild(badge);
    }
    var menuTrigger = document.createElement("button");
    menuTrigger.type = "button";
    menuTrigger.className = "chat-message-menu-trigger";
    menuTrigger.setAttribute("aria-label", "Message options");
    menuTrigger.setAttribute("aria-haspopup", "menu");
    menuTrigger.setAttribute("aria-expanded", "false");
    menuTrigger.dataset.messageMenuTrigger = "";
    menuTrigger.textContent = "⋯";
    heading.append(sender, menuTrigger);
    item.appendChild(heading);
    if (message.is_forwarded) {
      var forwardedLabel = document.createElement("small");
      forwardedLabel.className = "chat-message-forwarded";
      forwardedLabel.textContent = "↪ Forwarded";
      item.appendChild(forwardedLabel);
    }
    var time = document.createElement("time");
    time.textContent = message.created_at;
    if (message.image) {
      var image = document.createElement("img");
      image.className = "message-image";
      image.src = message.image;
      image.alt = "Image from " + message.sender_name;
      image.loading = "lazy";
      item.appendChild(image);
    }
    if (message.audio) {
      var audio = document.createElement("audio");
      audio.className = "message-audio";
      audio.controls = true;
      audio.preload = "metadata";
      audio.src = message.audio;
      item.appendChild(audio);
    }
    if (message.text) {
      var paragraph = document.createElement("p");
      paragraph.className = "chat-message-text";
      paragraph.textContent = message.text;
      item.appendChild(paragraph);
    }
    var meta = document.createElement("footer");
    meta.className = "chat-message-meta";
    var star = document.createElement("span");
    star.className = "chat-message-star";
    star.dataset.messageStar = "";
    star.textContent = "☆ Starred";
    star.hidden = !message.is_starred;
    var pin = document.createElement("span");
    pin.className = "chat-message-pin";
    pin.dataset.messagePin = "";
    pin.textContent = "📌 Pinned";
    pin.hidden = !message.is_pinned;
    var edited = document.createElement("small");
    edited.className = "chat-message-edited";
    edited.dataset.messageEdited = "";
    edited.textContent = "Edited";
    edited.hidden = !message.edited_at;
    if (message.is_pending) {
      var status = document.createElement("small");
      status.className = "chat-message-status";
      status.dataset.messageStatus = "";
      status.setAttribute("role", "status");
      status.textContent = "Sending";
      meta.append(star, pin, edited, status, time);
      item.dataset.clientId = message.client_id;
      item.classList.add("is-sending");
    } else {
      meta.append(star, pin, edited, time);
    }
    item.appendChild(meta);
    var welcome = chatMessages.querySelector(".chat-welcome");
    if (welcome) welcome.remove();
    chatMessages.insertBefore(item, typingIndicator);
    scrollChatToBottom();
    return item;
  }

  function reconcileLiveMessage(message) {
    if (message && message.client_id) {
      var pendingItem = Array.from(chatMessages.querySelectorAll(".chat-message[data-client-id]")).find(function (item) {
        return item.dataset.clientId === String(message.client_id);
      });
      if (pendingItem) {
        knownMessageIds.delete(pendingItem.dataset.messageId);
        pendingItem.dataset.messageId = String(message.id);
        pendingItem.dataset.senderId = String(message.sender_id);
        pendingItem.dataset.createdAt = message.created_at_iso || "";
        pendingItem.dataset.canEdit = message.text && message.created_at_iso ? "true" : "false";
        pendingItem.removeAttribute("data-client-id");
        pendingItem.classList.remove("is-sending");
        knownMessageIds.add(String(message.id));
        var image = pendingItem.querySelector(".message-image");
        if (message.image && image) image.src = message.image;
        var audio = pendingItem.querySelector(".message-audio");
        if (message.audio && audio) audio.src = message.audio;
        var text = pendingItem.querySelector(".chat-message-text");
        if (message.text && text) text.textContent = message.text;
        var status = pendingItem.querySelector("[data-message-status]");
        if (status) status.remove();
        var time = pendingItem.querySelector("time");
        if (time && message.created_at) time.textContent = message.created_at;
        return pendingItem;
      }
    }
    return appendLiveMessage(message);
  }

  if (socket) {
    socket.on("new_message", function (message) {
      if (String(message.conversation_id) === String(conversationId)) {
        reconcileLiveMessage(message);
        if (String(message.sender_id) !== String(currentUserId)
          && document.visibilityState === "visible" && socket.connected) {
          socket.emit("mark_conversation_read", {conversation_id: Number(conversationId)});
        }
      }
    });
    socket.on("message_updated", function (message) {
      if (String(message.conversation_id) === String(conversationId)) {
        applyMessageUpdate(message);
      }
    });
    socket.on("typing", function (data) {
      if (String(data.conversation_id) !== String(conversationId)) return;
      if (typingIndicator) {
        if (data.typing) {
          typingIndicator.hidden = false;
          typingIndicator.querySelector("b").textContent = data.name + " is typing";
          clearTimeout(typingTimer);
          typingTimer = setTimeout(function () {
            typingIndicator.hidden = true;
          }, 3000);
        } else {
          typingIndicator.hidden = true;
        }
      }
    });
  }

  chatInput.addEventListener("input", function () {
    if (!socket || !socket.connected) return;
    socket.emit("typing", {conversation_id: Number(conversationId), typing: true});
    clearTimeout(stopTimer);
    stopTimer = setTimeout(function () {
      socket.emit("typing", {conversation_id: Number(conversationId), typing: false});
    }, 900);
  });

  chatForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    var text = chatInput.value.trim();
    var imageFile = chatImageInput.files && chatImageInput.files[0];
    if (!text && !imageFile && !voiceBlob) return;
    chatSendButton.disabled = true;
    showChatSendError("");
    var clientId = window.crypto && typeof window.crypto.randomUUID === "function"
      ? window.crypto.randomUUID()
      : Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
    var pendingMessage = appendLiveMessage({
      id: "pending-" + clientId,
      client_id: clientId,
      sender_id: currentUserId,
      sender_name: chatPanel.dataset.currentUserName,
      sender_verified: chatPanel.dataset.currentUserVerified === "true",
      text: text,
      image: chatImagePreviewUrl,
      audio: voicePreviewUrl,
      created_at: new Date().toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}),
      is_pending: true,
    });
    chatInput.value = "";
    try {
      var sent;
      if (imageFile || voiceBlob) {
        var formData = new FormData(chatForm);
        formData.set("text", text);
        formData.set("client_id", clientId);
        if (voiceBlob) {
          var extension = voiceBlob.type.indexOf("ogg") !== -1 ? "ogg" : voiceBlob.type.indexOf("mp4") !== -1 ? "m4a" : "weba";
          formData.append("audio", voiceBlob, "voice-message." + extension);
        }
        sent = await api("/api/messages/" + conversationId, formData);
      } else {
        sent = await api("/api/messages/" + conversationId, {text: text, client_id: clientId});
      }
      reconcileLiveMessage(sent);
      clearChatPhoto();
      clearVoiceMessage();
    } catch (error) {
      if (pendingMessage && pendingMessage.classList.contains("is-sending")) {
        knownMessageIds.delete(pendingMessage.dataset.messageId);
        pendingMessage.remove();
      }
      if (!chatInput.value) chatInput.value = text;
      showChatSendError(error.message);
    } finally {
      chatSendButton.disabled = false;
    }
  });

  scrollChatToBottom();
}
