# frozen_string_literal: true

require "nokogiri"
require "uri"

module ParserFixLoop
  # Ruby port of parsers/hn.py: Hacker News front page HTML -> Array<HnParser::Item>.
  # Same contract as the Python parser: pure, raises ParseError on missing structure
  # instead of guessing, and produces output identical to the Python .expected.json.
  class HnParser
    BASE_URL = "https://news.ycombinator.com/"
    LEADING_INT = /\A\s*(\d[\d,]*)/

    class ParseError < StandardError; end

    Item = Struct.new(:id, :rank, :title, :url, :points, :author, :comments, keyword_init: true)

    def self.parse(html) = new(html).items

    def initialize(html)
      @doc = Nokogiri::HTML5(html)
    end

    def items
      @doc.css("tr.athing").map { |row| parse_row(row) }
    end

    private

    def parse_row(row)
      rank = row.at_css("span.rank")
      link = row.at_css("span.titleline > a")
      raise ParseError, "story row #{row['id']} lacks rank or title link" unless rank && link

      points, author, comments = parse_subtext(row.next_element&.at_css("td.subtext"))
      Item.new(
        id: Integer(row["id"], 10),
        rank: leading_int(rank.text),
        title: link.text.strip,
        url: absolute(link["href"].to_s),
        points:, author:, comments:
      )
    end

    # [points, author, comments] from the row under a story. Job posts have none of them.
    def parse_subtext(subtext)
      user = subtext&.at_css('a[href^="user?id="]')
      return [nil, nil, nil] unless user

      score = subtext.at_css("span.score")
      comments = subtext.css("a").reduce(nil) do |found, link|
        label = link.text.strip
        if label == "discuss" then 0
        elsif label.include?("comment") then leading_int(label)
        else found
        end
      end
      [score && leading_int(score.text), user.text.strip, comments]
    end

    def absolute(href)
      href.match?(%r{\Ahttps?://}) ? href : URI.join(BASE_URL, href).to_s
    end

    def leading_int(text)
      match = LEADING_INT.match(text) or raise ParseError, "expected a number at the start of #{text.inspect}"
      Integer(match[1].delete(","), 10)
    end
  end
end
