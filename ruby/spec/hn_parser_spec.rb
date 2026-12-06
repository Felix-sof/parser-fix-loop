# frozen_string_literal: true

require "json"
require_relative "../lib/hn_parser"

# Shares fixtures and reviewed oracles with the Python tests: both ports must agree.
RSpec.describe ParserFixLoop::HnParser do
  fixtures = Dir[File.expand_path("../../tests/offline/fixtures/hn/*.expected.json", __dir__)]

  it "has fixtures to check against" do
    expect(fixtures.size).to be >= 2
  end

  fixtures.each do |expected_path|
    context File.basename(expected_path, ".expected.json") do
      let(:html) { File.read(expected_path.sub(".expected.json", ".html"), encoding: "UTF-8") }
      let(:expected) { JSON.parse(File.read(expected_path, encoding: "UTF-8")) }
      let(:items) { described_class.parse(html) }

      it "matches the Python parser's reviewed output exactly" do
        expect(items.map { |item| item.to_h.transform_keys(&:to_s) }).to eq(expected)
      end

      it "returns ranks 1..N" do
        expect(items.map(&:rank)).to eq((1..items.size).to_a)
      end
    end
  end

  it "treats job posts as having no points, author or comments" do
    html = File.read(File.expand_path("../../tests/offline/fixtures/hn/20261206-front.html", __dir__))
    job = described_class.parse(html).find { |item| item.author.nil? }
    expect(job).to have_attributes(points: nil, comments: nil)
  end

  it "raises instead of guessing when the title markup changes" do
    html = '<table><tr class="athing" id="1"><td><span class="rank">1.</span>' \
           '<span class="storyline"><a href="https://x.test">Hi</a></span></td></tr></table>'
    expect { described_class.parse(html) }.to raise_error(described_class::ParseError, /lacks rank or title/)
  end
end
