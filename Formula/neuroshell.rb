# typed: false
# frozen_string_literal: true

# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# Homebrew Formula for NeuroShell Enterprise Terminal

class Neuroshell < Formula
  desc "Candidate local-first developer terminal; manual Python 3.12 bootstrap required"
  homepage "https://github.com/ASWorks-Studios/neuroshell"
  version "5.18.0"
  license "Apache-2.0"

  # Review-only Linux template, not a certified Homebrew channel.
  # macOS is experimental and is not part of the qualified release matrix.
  depends_on :linux

  on_linux do
    url "https://github.com/ASWorks-Studios/neuroshell/releases/download/v5.18.0/NeuroShell-linux-x86_64.zip"
    sha256 "REPLACE_AT_RELEASE" # resolved by scripts/check_packaging_consistency.py render
  end

  # After extraction, use Python 3.12 to run libexec/install_runtime.py.
  # A package-manager install alone does not provision the verified runtime.
  def install
    libexec.install Dir["*"]
    bin.install_symlink libexec/"neuroshell"
  end

  test do
    assert_match "NeuroShell", shell_output("#{bin}/neuroshell --help", 0)
  end
end
