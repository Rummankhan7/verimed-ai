import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import time

class PubMedClient:
    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    def search_and_fetch(self, query, max_results=2):
        # Rate limiting: max 3 req/sec without API key
        time.sleep(0.4) 

        # 1. ESearch to get PMIDs
        search_url = f"{self.BASE_URL}/esearch.fcgi?" + urllib.parse.urlencode({
            "db": "pubmed", "term": query, "retmode": "json", "retmax": max_results
        })
        
        try:
            with urllib.request.urlopen(search_url, timeout=10) as resp:
                import json
                data = json.loads(resp.read())
                id_list = data.get("esearchresult", {}).get("idlist", [])
        except Exception as e:
            print(f"PubMed ESearch failed: {e}")
            return []

        if not id_list:
            return []

        time.sleep(0.4)

        # 2. EFetch to get abstracts
        fetch_url = f"{self.BASE_URL}/efetch.fcgi?" + urllib.parse.urlencode({
            "db": "pubmed", "id": ",".join(id_list), "retmode": "xml"
        })

        results = []
        try:
            with urllib.request.urlopen(fetch_url, timeout=15) as resp:
                xml_data = resp.read()
                root = ET.fromstring(xml_data)
                
                for article in root.findall(".//PubmedArticle"):
                    pmid = article.findtext(".//PMID")
                    title = article.findtext(".//ArticleTitle")
                    
                    # Get abstract (handle multiple parts)
                    abstract_parts = []
                    for abs_text in article.findall(".//AbstractText"):
                        if abs_text.text:
                            abstract_parts.append(abs_text.text)
                    abstract = " ".join(abstract_parts)
                    
                    year = article.findtext(".//PubDate/Year")
                    
                    if title and abstract:
                        results.append({
                            "pmid": pmid,
                            "title": title,
                            "abstract": abstract,
                            "source": f"PubMed (PMID: {pmid})",
                            "publication_date": year
                        })
        except Exception as e:
            print(f"PubMed EFetch failed: {e}")
            
        return results

pubmed = PubMedClient()