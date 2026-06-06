from toa.utils import URIHelper, parse_data_uri

if __name__ == "__main__":

    def test():
        data_uri = "data:image/png;charset=utf-8;base64,SGVsbG8sIFdvcmxkISBUaGlzIGlzIGEgdmFsaWQgQmFzZTY0IHN0cmluZy4="
        data, mime_type, extension, encoding = parse_data_uri(data_uri)

        print(f"Extension: {extension}")  # .png
        print(f"MIME Type: {mime_type}")  # image/png
        print(f"Encoding: {encoding}")  # utf-8

        test_cases = [
            "ftp://localhost:8000",
            "ftps://localhost:8000",
            "http://localhost:8000",
            "https://localhost:8000",
            "file:",
            "/path/to.ext",
            "abc.txt",
            "data:",
        ]

        print([URIHelper.is_local(x) for x in test_cases])
        print([URIHelper.is_data_uri(x) for x in test_cases])

    test()
