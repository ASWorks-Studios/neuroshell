cask "neuroshell-terminal" do
  version "5.20.0"

  on_arm do
    sha256 "98479e25148381d7afe69d5cdf6e1c383f4f945ef3b57021dcb609032af8594a"
    url "https://github.com/ASWorks-Studios/neuroshell/releases/download/v#{version}/NeuroShell-Terminal-#{version}-arm64.dmg"
  end

  on_intel do
    sha256 "REPLACE_AT_RELEASE"
    url "https://github.com/ASWorks-Studios/neuroshell/releases/download/v#{version}/NeuroShell-Terminal-#{version}-x64.dmg"
  end

  name "NeuroShell Terminal"
  desc "Local-first AI-assisted developer terminal with offline Dual-Engine v2 models"
  homepage "https://github.com/ASWorks-Studios/neuroshell"

  depends_on macos: ">= :big_sur"

  app "NeuroShell Terminal.app"

  zap trash: [
    "~/.neuroshell",
    "~/Library/Application Support/dev.neuroshell.terminal",
    "~/Library/Caches/dev.neuroshell.terminal",
    "~/Library/Preferences/dev.neuroshell.terminal.plist",
    "~/Library/WebKit/dev.neuroshell.terminal",
  ]

  caveats <<~EOS
    NeuroShell Terminal is distributed ad-hoc signed (unsigned / not Apple notarized).
    Install with:
      brew install --cask --no-quarantine neuroshell-terminal

    If macOS Gatekeeper blocks the first launch, run:
      xattr -cr "/Applications/NeuroShell Terminal.app"

    Verify checksums against SHA256SUMS.txt on the GitHub Release page.
    See: https://github.com/ASWorks-Studios/neuroshell/blob/v#{version}/docs/UNSIGNED_INSTALL_GUIDE.md
  EOS
end
